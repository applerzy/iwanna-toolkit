const ASF_HEADER: [u8; 16] = [
    0x30, 0x26, 0xb2, 0x75, 0x8e, 0x66, 0xcf, 0x11, 0xa6, 0xd9, 0x00, 0xaa, 0x00, 0x62, 0xce, 0x6c,
];

pub(in crate::game) fn has_magic(bytes: &[u8]) -> bool {
    bytes.starts_with(&ASF_HEADER)
}

pub(in crate::game) fn has_extension(extension: &[u8]) -> bool {
    extension.strip_prefix(b".").unwrap_or(extension).eq_ignore_ascii_case(b"wma")
}

#[cfg(windows)]
pub(in crate::game) use windows::decode;

#[cfg(not(windows))]
pub(in crate::game) fn decode(_: &[u8]) -> Option<Box<[u8]>> {
    None
}

#[cfg(windows)]
mod windows {
    use super::super::pcm16_wav_header;
    use crate::render::opengl::{GetProcAddress, HMODULE};
    use std::{
        ffi::{c_void, CStr},
        mem,
        ptr::{self, NonNull},
        slice,
    };

    type HResult = i32;
    type Object = *mut *const c_void;

    const FIRST_AUDIO_STREAM: u32 = 0xffff_fffd;
    const ALL_STREAMS: u32 = 0xffff_fffe;
    const READER_ERROR: u32 = 0x01;
    const END_OF_STREAM: u32 = 0x02;
    const CURRENT_MEDIA_TYPE_CHANGED: u32 = 0x20;
    const RPC_E_CHANGED_MODE: HResult = 0x8001_0106_u32 as i32;
    const LOAD_LIBRARY_SEARCH_SYSTEM32: u32 = 0x800;
    const MF_VERSION: u32 = 0x0002_0070;

    // GUID layout and COM slot offsets come from the Windows SDK headers.
    #[repr(C)]
    #[derive(PartialEq, Eq)]
    struct Guid(u32, u16, u16, [u8; 8]);

    const IID_ATTRIBUTES: Guid = Guid(0x2cd2d921, 0xc447, 0x44a7, 0xa13c4adabfc247e3_u64.to_be_bytes());
    const CONTENT_TYPE: Guid = Guid(0xfc358289, 0x3cb6, 0x460c, 0xa424b6681260375a_u64.to_be_bytes());
    const MAJOR_TYPE: Guid = Guid(0x48eba18e, 0xf8c9, 0x4687, 0xbf110a74c9f96a8f_u64.to_be_bytes());
    const SUBTYPE: Guid = Guid(0xf7e34c9a, 0x42e8, 0x4714, 0xb74bcb29d72c35e5_u64.to_be_bytes());
    const CHANNELS: Guid = Guid(0x37e48bf5, 0x645e, 0x4c5b, 0x89deada9e29b696a_u64.to_be_bytes());
    const SAMPLE_RATE: Guid = Guid(0x5faeeae7, 0x0290, 0x4c31, 0x9e8ac534f68d9dba_u64.to_be_bytes());
    const BITS_PER_SAMPLE: Guid = Guid(0xf2deb57f, 0x40fa, 0x4764, 0xaa33ed4f2d1ff669_u64.to_be_bytes());
    const AUDIO: Guid = Guid(0x73647561, 0, 0x10, 0x800000aa00389b71_u64.to_be_bytes());
    const PCM: Guid = Guid(1, 0, 0x10, 0x800000aa00389b71_u64.to_be_bytes());

    #[repr(C)]
    struct Unknown {
        query_interface: unsafe extern "system" fn(Object, &Guid, *mut Object) -> HResult,
        _add_ref: usize,
        release: unsafe extern "system" fn(Object) -> u32,
    }

    #[repr(C)]
    struct Stream {
        _through_read: [usize; 4],
        write: unsafe extern "system" fn(Object, *const u8, u32, *mut u32) -> HResult,
        seek: unsafe extern "system" fn(Object, i64, u32, *mut u64) -> HResult,
    }

    #[repr(C)]
    struct Attributes {
        _through_compare: [usize; 7],
        get_u32: unsafe extern "system" fn(Object, &Guid, *mut u32) -> HResult,
        _get_u64_and_double: [usize; 2],
        get_guid: unsafe extern "system" fn(Object, &Guid, *mut Guid) -> HResult,
        _through_delete_all: [usize; 10],
        set_u32: unsafe extern "system" fn(Object, &Guid, u32) -> HResult,
        _set_u64_and_double: [usize; 2],
        set_guid: unsafe extern "system" fn(Object, &Guid, &Guid) -> HResult,
        set_string: unsafe extern "system" fn(Object, &Guid, *const u16) -> HResult,
    }

    #[repr(C)]
    struct Reader {
        _through_get_stream_selection: [usize; 4],
        select_stream: unsafe extern "system" fn(Object, u32, i32) -> HResult,
        _get_native_media_type: usize,
        get_type: unsafe extern "system" fn(Object, u32, *mut Object) -> HResult,
        set_type: unsafe extern "system" fn(Object, u32, *mut u32, Object) -> HResult,
        _set_current_position: usize,
        read_sample:
            unsafe extern "system" fn(Object, u32, u32, *mut u32, *mut u32, *mut i64, *mut Object) -> HResult,
    }

    #[repr(C)]
    struct Sample {
        _through_get_buffer_by_index: [usize; 41],
        contiguous_buffer: unsafe extern "system" fn(Object, *mut Object) -> HResult,
    }

    #[repr(C)]
    struct Buffer {
        _unknown: [usize; 3],
        lock: unsafe extern "system" fn(Object, *mut *mut u8, *mut u32, *mut u32) -> HResult,
        unlock: unsafe extern "system" fn(Object) -> HResult,
    }

    #[link(name = "ole32")]
    extern "system" {
        fn CoInitializeEx(reserved: *mut c_void, flags: u32) -> HResult;
        fn CoUninitialize();
        fn CreateStreamOnHGlobal(memory: *mut c_void, delete_on_release: i32, stream: *mut Object) -> HResult;
    }

    #[link(name = "kernel32")]
    extern "system" {
        fn LoadLibraryExW(name: *const u16, file: *mut c_void, flags: u32) -> HMODULE;
        fn FreeLibrary(module: HMODULE) -> i32;
    }

    fn succeeded(result: HResult) -> Option<()> {
        (result >= 0).then_some(())
    }

    struct Library(HMODULE);

    impl Library {
        fn load(name: &str) -> Option<Self> {
            let name: Vec<_> = name.encode_utf16().chain([0]).collect();
            let module = unsafe { LoadLibraryExW(name.as_ptr(), ptr::null_mut(), LOAD_LIBRARY_SEARCH_SYSTEM32) };
            (!module.is_null()).then(|| Self(module))
        }

        fn symbol(&self, name: &CStr) -> Option<NonNull<c_void>> {
            NonNull::new(unsafe { GetProcAddress(self.0, name.as_ptr()) }.cast_mut())
        }
    }

    impl Drop for Library {
        fn drop(&mut self) {
            unsafe { FreeLibrary(self.0) };
        }
    }

    struct Apartment(bool);

    impl Apartment {
        fn enter() -> Option<Self> {
            match unsafe { CoInitializeEx(ptr::null_mut(), 0) } {
                // COM is already initialized in a different apartment model on this thread.
                RPC_E_CHANGED_MODE => Some(Self(false)),
                status => succeeded(status).map(|()| Self(true)),
            }
        }
    }

    impl Drop for Apartment {
        fn drop(&mut self) {
            if self.0 {
                unsafe { CoUninitialize() };
            }
        }
    }

    struct MediaFoundation(unsafe extern "system" fn() -> HResult);

    impl Drop for MediaFoundation {
        fn drop(&mut self) {
            unsafe { (self.0)() };
        }
    }

    struct Com(Object);

    impl Com {
        fn receive(call: impl FnOnce(*mut Object) -> HResult) -> Option<Self> {
            let mut object = ptr::null_mut();
            succeeded(call(&mut object))?;
            Self::from_raw(object)
        }

        fn from_raw(object: Object) -> Option<Self> {
            (!object.is_null()).then(|| Self(object))
        }

        // The caller supplies the SDK vtable for this interface or a base interface.
        unsafe fn vtable<T>(&self) -> &T {
            &*(*self.0).cast::<T>()
        }
    }

    impl Drop for Com {
        fn drop(&mut self) {
            unsafe { (self.vtable::<Unknown>().release)(self.0) };
        }
    }

    unsafe fn current_format(reader: &Com) -> Option<(u16, u32)> {
        let media_type = Com::receive(|out| (reader.vtable::<Reader>().get_type)(reader.0, FIRST_AUDIO_STREAM, out))?;
        let attributes = media_type.vtable::<Attributes>();
        let mut subtype = Guid(0, 0, 0, [0; 8]);
        succeeded((attributes.get_guid)(media_type.0, &SUBTYPE, &mut subtype))?;
        let get = |key| {
            let mut value = 0;
            succeeded((attributes.get_u32)(media_type.0, key, &mut value))?;
            Some(value)
        };
        let channels = u16::try_from(get(&CHANNELS)?).ok()?;
        let rate = get(&SAMPLE_RATE)?;
        (subtype == PCM && get(&BITS_PER_SAMPLE)? == 16 && channels > 0 && rate > 0).then_some((channels, rate))
    }

    unsafe fn append_sample(sample: &Com, wav: &mut Vec<u8>) -> Option<()> {
        let buffer = Com::receive(|out| (sample.vtable::<Sample>().contiguous_buffer)(sample.0, out))?;
        let methods = buffer.vtable::<Buffer>();
        let (mut data, mut len) = (ptr::null_mut(), 0);
        succeeded((methods.lock)(buffer.0, &mut data, ptr::null_mut(), &mut len))?;
        let append = (|| {
            let len = len as usize;
            u32::try_from(wav.len().checked_add(len)?.checked_sub(8)?).ok()?;
            if len != 0 {
                let data = NonNull::new(data)?;
                wav.try_reserve(len).ok()?;
                wav.extend_from_slice(slice::from_raw_parts(data.as_ptr(), len));
            }
            Some(())
        })();
        succeeded((methods.unlock)(buffer.0))?;
        append
    }

    pub(in crate::game) fn decode(bytes: &[u8]) -> Option<Box<[u8]>> {
        let len = u32::try_from(bytes.len()).ok()?;
        let _apartment = Apartment::enter()?;
        let platform = Library::load("mfplat.dll")?;
        let readwrite = Library::load("mfreadwrite.dll")?;

        // Keep the libraries and COM apartment alive until every MF interface is released.
        unsafe {
            let startup: unsafe extern "system" fn(u32, u32) -> HResult =
                mem::transmute(platform.symbol(c"MFStartup")?.as_ptr());
            let shutdown = mem::transmute(platform.symbol(c"MFShutdown")?.as_ptr());
            let create_byte_stream: unsafe extern "system" fn(Object, *mut Object) -> HResult =
                mem::transmute(platform.symbol(c"MFCreateMFByteStreamOnStream")?.as_ptr());
            let create_reader: unsafe extern "system" fn(Object, Object, *mut Object) -> HResult =
                mem::transmute(readwrite.symbol(c"MFCreateSourceReaderFromByteStream")?.as_ptr());
            let create_media_type: unsafe extern "system" fn(*mut Object) -> HResult =
                mem::transmute(platform.symbol(c"MFCreateMediaType")?.as_ptr());
            succeeded(startup(MF_VERSION, 0))?;
            let _mf = MediaFoundation(shutdown);

            let stream = Com::receive(|out| CreateStreamOnHGlobal(ptr::null_mut(), 1, out))?;
            let stream_methods = stream.vtable::<Stream>();
            let mut written = 0;
            succeeded((stream_methods.write)(stream.0, bytes.as_ptr(), len, &mut written))?;
            (written == len).then_some(())?;
            succeeded((stream_methods.seek)(stream.0, 0, 0, ptr::null_mut()))?;
            let byte_stream = Com::receive(|out| create_byte_stream(stream.0, out))?;
            let attributes = Com::receive(|out| {
                (byte_stream.vtable::<Unknown>().query_interface)(byte_stream.0, &IID_ATTRIBUTES, out)
            })?;
            // The memory stream has no filename for the ASF byte-stream handler to inspect.
            let mime: Vec<_> = "audio/x-ms-wma".encode_utf16().chain([0]).collect();
            succeeded((attributes.vtable::<Attributes>().set_string)(attributes.0, &CONTENT_TYPE, mime.as_ptr()))?;

            let reader = Com::receive(|out| create_reader(byte_stream.0, ptr::null_mut(), out))?;
            let methods = reader.vtable::<Reader>();
            succeeded((methods.select_stream)(reader.0, ALL_STREAMS, 0))?;
            succeeded((methods.select_stream)(reader.0, FIRST_AUDIO_STREAM, 1))?;
            let media_type = Com::receive(|out| create_media_type(out))?;
            let attributes = media_type.vtable::<Attributes>();
            succeeded((attributes.set_guid)(media_type.0, &MAJOR_TYPE, &AUDIO))?;
            succeeded((attributes.set_guid)(media_type.0, &SUBTYPE, &PCM))?;
            succeeded((attributes.set_u32)(media_type.0, &BITS_PER_SAMPLE, 16))?;
            succeeded((methods.set_type)(reader.0, FIRST_AUDIO_STREAM, ptr::null_mut(), media_type.0))?;

            let format = current_format(&reader)?;
            let mut wav = vec![0; 44];
            loop {
                let (mut flags, mut sample) = (0, ptr::null_mut());
                let status = (methods.read_sample)(
                    reader.0, FIRST_AUDIO_STREAM, 0, ptr::null_mut(), &mut flags, ptr::null_mut(), &mut sample,
                );
                let sample = Com::from_raw(sample);
                succeeded(status)?;
                if flags & READER_ERROR != 0
                    || (flags & CURRENT_MEDIA_TYPE_CHANGED != 0 && current_format(&reader)? != format)
                {
                    return None;
                }
                if let Some(sample) = sample {
                    append_sample(&sample, &mut wav)?;
                }
                if flags & END_OF_STREAM != 0 {
                    break;
                }
            }
            let (channels, rate) = format;
            let data_len = wav.len() - 44;
            if data_len % (usize::from(channels) * 2) != 0 {
                return None;
            }
            wav[..44].copy_from_slice(&pcm16_wav_header(channels, rate, data_len)?);
            Some(wav.into_boxed_slice())
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn detects_full_asf_header_and_case_insensitive_wma_extension() {
        let mut header = ASF_HEADER;
        assert!(has_magic(&header));
        assert!(!has_magic(&header[..15]));
        header[15] ^= 1;
        assert!(!has_magic(&header));
        for extension in [b".wMa".as_slice(), b"WMA"] {
            assert!(has_extension(extension));
        }
        assert!(!has_extension(b"wmv"));
    }
}
