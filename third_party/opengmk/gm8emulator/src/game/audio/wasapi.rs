use libsoundio_sys::*;
use std::{
    ffi::CStr,
    num::{NonZeroU16, NonZeroU32},
    ptr::{self, NonNull},
    sync::{atomic::{AtomicI32, AtomicUsize, Ordering}, Weak},
    time::Duration,
};
use udon::source::{ChannelCount, Sample, SampleRate, Source};

pub(super) struct Output {
    session: NonNull<SoundIo>,
    stream: Option<NonNull<SoundIoOutStream>>,
}

// The unopened stream and session move to one audio worker. Only libsoundio's
// render thread accesses the installed callback; destruction joins that thread.
unsafe impl Send for Output {}

impl Drop for Output {
    fn drop(&mut self) {
        unsafe {
            if let Some(stream) = self.stream.take() {
                soundio_outstream_destroy(stream.as_ptr());
            }
            soundio_destroy(self.session.as_ptr());
        }
    }
}

fn check(code: i32) -> Result<(), String> {
    if code == 0 {
        Ok(())
    } else {
        Err(unsafe { CStr::from_ptr(soundio_strerror(code)) }.to_string_lossy().into_owned())
    }
}

impl Output {
    pub(super) fn new() -> Result<Self, String> {
        unsafe {
            let session = NonNull::new(soundio_create()).ok_or("failed to allocate SoundIo session")?;
            let mut output = Self { session, stream: None };
            let session = session.as_ptr();
            (*session).on_backend_disconnect = Some(backend_disconnected);
            // Automatic backend selection can succeed with Dummy, which discards all PCM.
            check(soundio_connect_backend(session, SoundIoBackend::SoundIoBackendWasapi))?;
            soundio_flush_events(session);
            let index = soundio_default_output_device_index(session);
            if index < 0 {
                return Err("no default WASAPI output device".into());
            }
            let device = soundio_get_output_device(session, index);
            if device.is_null() {
                return Err("could not read default WASAPI output device".into());
            }
            let result = configure_stream(device);
            soundio_device_unref(device);
            output.stream = Some(result?);
            Ok(output)
        }
    }

    pub(super) fn format(&self) -> (SampleRate, ChannelCount) {
        let stream = unsafe { self.stream.unwrap().as_ref() };
        (NonZeroU32::new(stream.sample_rate as u32).unwrap(),
         NonZeroU16::new(stream.layout.channel_count as u16).unwrap())
    }

    pub(super) fn play<S: Source + Send>(self, source: S, owner: Weak<()>, trace: bool) -> Result<(), String> {
        let error = AtomicI32::new(0);
        let submitted = AtomicUsize::new(0);
        let mut render = Render { source, pcm: Vec::new(), error: &error, submitted: trace.then_some(&submitted) };
        // Keep the callback data alive until all backend threads are joined, including on open/start error.
        let output = self;
        unsafe {
            let stream = output.stream.unwrap().as_ptr();
            let session = output.session.as_ptr();
            (*session).userdata = ptr::from_ref(&error).cast_mut().cast();
            (*stream).userdata = ptr::from_mut(&mut render).cast();
            (*stream).write_callback = render_samples::<S>;
            (*stream).error_callback = Some(stream_failed::<S>);
            check(soundio_outstream_open(stream))
                .and_then(|()| check((*stream).layout_error))
                .and_then(|()| check(soundio_outstream_start(stream)))
                .and_then(|()| {
                    let mut logged = false;
                    while owner.strong_count() > 0 && error.load(Ordering::Acquire) == 0 {
                        soundio_flush_events(session);
                        let count = submitted.load(Ordering::Relaxed);
                        if count > 0 && !logged {
                            eprintln!("[AUDIO_OUTPUT] backend=WASAPI nonzero_samples_submitted={count}");
                            logged = true;
                        }
                        std::thread::sleep(Duration::from_millis(20));
                    }
                    check(error.load(Ordering::Acquire))
                })
        }
    }
}

unsafe fn configure_stream(device: *mut SoundIoDevice) -> Result<NonNull<SoundIoOutStream>, String> {
    use SoundIoFormat::{SoundIoFormatFloat32LE, SoundIoFormatS16LE};

    check((*device).probe_error)?;
    let format = [SoundIoFormatFloat32LE, SoundIoFormatS16LE].into_iter()
        .find(|&format| soundio_device_supports_format(device, format) != 0).ok_or("no supported PCM output format")?;
    let rate = (*device).sample_rate_current;
    let layout = (*device).current_layout;
    if rate <= 0 || layout.channel_count <= 0 {
        return Err("invalid WASAPI mix rate or channel layout".into());
    }
    let stream = NonNull::new(soundio_outstream_create(device)).ok_or("failed to allocate WASAPI stream")?;
    (*stream.as_ptr()).format = format;
    (*stream.as_ptr()).sample_rate = rate;
    (*stream.as_ptr()).layout = layout;
    (*stream.as_ptr()).software_latency = 0.04;
    (*stream.as_ptr()).name = c"OpenGMK".as_ptr();
    Ok(stream)
}

extern "C" fn backend_disconnected(session: *mut SoundIo, error: i32) {
    unsafe {
        if let Some(status) = (*session).userdata.cast::<AtomicI32>().as_ref() {
            status.store(error, Ordering::Release);
        }
    }
}

struct Render<'a, S> {
    source: S,
    pcm: Vec<Sample>,
    error: &'a AtomicI32,
    submitted: Option<&'a AtomicUsize>,
}

extern "C" fn stream_failed<S>(stream: *mut SoundIoOutStream, error: i32) {
    unsafe { (*(*stream).userdata.cast::<Render<'_, S>>()).error.store(error, Ordering::Release) };
}

unsafe extern "C" fn render_samples<S: Source>(stream: *mut SoundIoOutStream, _: i32, mut remaining: i32) {
    let render = &mut *(*stream).userdata.cast::<Render<'_, S>>();
    let channels = (*stream).layout.channel_count as usize;
    while remaining > 0 {
        let mut frames = remaining;
        let mut areas = ptr::null_mut();
        let error = soundio_outstream_begin_write(stream, &mut areas, &mut frames);
        if error != 0 {
            render.error.store(error, Ordering::Release);
            return;
        }
        if frames == 0 {
            return;
        }
        render.pcm.resize(frames as usize * channels, 0.0);
        let written = render.source.write_samples(&mut render.pcm);
        render.pcm[written..].fill(0.0);
        let areas = std::slice::from_raw_parts(areas, channels);
        let nonzero = write_pcm((*stream).format, &render.pcm, areas, render.submitted.is_some());
        let error = soundio_outstream_end_write(stream);
        if error != 0 {
            render.error.store(error, Ordering::Release);
            return;
        }
        if let Some(submitted) = render.submitted {
            submitted.fetch_add(nonzero, Ordering::Relaxed);
        }
        remaining -= frames;
    }
}

unsafe fn write_pcm(format: SoundIoFormat, samples: &[Sample], areas: &[SoundIoChannelArea], count: bool) -> usize {
    let mut nonzero = 0;
    for (frame, samples) in samples.chunks_exact(areas.len()).enumerate() {
        for (&sample, area) in samples.iter().zip(areas) {
            let target = area.ptr.add(frame * area.step as usize);
            if matches!(format, SoundIoFormat::SoundIoFormatFloat32LE) {
                target.cast::<f32>().write_unaligned(sample);
                nonzero += usize::from(count && sample != 0.0);
            } else {
                let sample = (sample * 32768.0) as i16;
                target.cast::<i16>().write_unaligned(sample);
                nonzero += usize::from(count && sample != 0);
            }
        }
    }
    nonzero
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn practice_audio_wasapi_writes_nonzero_integer_pcm() {
        let mut interleaved = [99i16; 6];
        let areas = [0, 1].map(|index| SoundIoChannelArea {
            ptr: unsafe { interleaved.as_mut_ptr().add(index) }.cast(),
            step: 4,
        });
        let count = unsafe { write_pcm(SoundIoFormat::SoundIoFormatS16LE, &[0.5, -0.5, 0.0, 0.0, 2.0, -2.0], &areas, true) };
        assert_eq!(count, 4);
        assert_eq!(interleaved, [16384, -16384, 0, 0, i16::MAX, i16::MIN]);
    }
}
