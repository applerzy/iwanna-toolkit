use super::{swap_red_blue, Args};
use crate::{game::Game, gml::Value};
use std::{fs, time::{Duration, UNIX_EPOCH}};

pub(super) fn call(game: &mut Game, name: &str, args: Args<'_>) -> Option<Value> {
    let real = |i| {
        let value = args.real(i);
        if value.is_finite() { value } else { 0.0 }
    };
    let (a, b, c, d, e, f) = (real(0), real(1), real(2), real(3), real(4), real(5));
    let degrees = a.to_radians();
    Some(match name {
        "__gm82core_checkstart" | "set_dll_loaddir" => true.into(),
        "__gm82core_cleardepth" => {
            game.renderer.clear_zbuf();
            true.into()
        },
        "angle_difference" => difference(a, b).into(),
        "angle_difference_3d" => {
            let left = direction(a, b);
            let right = direction(c, d);
            normalized_dot(left, right).clamp(-1.0, 1.0).acos().to_degrees().into()
        },
        "angle_abs" => a.rem_euclid(360.0).into(),
        "angle_mean" => (b + difference(a, b) * 0.5).rem_euclid(360.0).into(),
        "cosine" => (a + (b - a) * (1.0 - (c * std::f64::consts::PI).cos()) * 0.5).into(),
        "dsin" => degrees.sin().into(),
        "dcos" => degrees.cos().into(),
        "dtan" => degrees.tan().into(),
        "darcsin" => a.asin().to_degrees().into(),
        "darccos" => a.acos().to_degrees().into(),
        "darctan" => a.atan().to_degrees().into(),
        "darctan2" => a.atan2(b).to_degrees().into(),
        "dsecant" => degrees.cos().recip().into(),
        "secant" => a.cos().recip().into(),
        "esign" => (if a < 0.0 { -1 } else { 1 }).into(),
        "floorto" => (if b == 0.0 { a } else { (a / b).floor() * b }).into(),
        "ceilto" => (if b == 0.0 { a } else { (a / b).ceil() * b }).into(),
        "roundto" => (if b == 0.0 { a } else { (a / b).round() * b }).into(),
        "modwrap" => {
            let (start, end) = if args.len() == 2 { (0.0, b) } else { (b, c) };
            (if start == end { start } else { (a - start).rem_euclid((end - start).abs()) + start }).into()
        },
        "in_range" => (b.min(c) <= a && a <= b.max(c)).into(),
        "lerp2" | "clerp2" => {
            let t = if d == c { 0.0 } else { (e - c) / (d - c) };
            (a + (b - a) * if name == "clerp2" { t.clamp(0.0, 1.0) } else { t }).into()
        },
        "unlerp" => (if a == b { 0.0 } else { (c - a) / (b - a) }).into(),
        "approach" => (a + (b - a).clamp(-c.abs(), c.abs())).into(),
        "approach_angle" | "approach_angle_biased" => {
            (a + difference(b, a).clamp(-c.abs(), c.abs())).rem_euclid(360.0).into()
        },
        "inch" => (a + (b - a) * c).into(),
        "inch_angle" => (a + difference(b, a) * c).rem_euclid(360.0).into(),
        "color_reverse" | "rgb_to_bgr" => swap_red_blue(a as i64 as u32).into(),
        "color_inverse" => (0xffffff ^ (a as i64 as u32 & 0xffffff)).into(),
        "pivot_pos_x" => pivot_position(a, b, c)[0].into(),
        "pivot_pos_y" => pivot_position(a, b, c)[1].into(),
        "lengthdir_zx" => (a * direction(b, c)[0]).into(),
        "lengthdir_zy" => (a * direction(b, c)[1]).into(),
        "lengthdir_zz" => (a * c.to_radians().sin()).into(),
        "point_direction_pitch" => ((f - c).atan2((d - a).hypot(e - b)).to_degrees()).into(),
        "circle_in_circle" => {
            let distance = (d - a).hypot(e - b);
            (if distance + c <= f { 2 } else if distance <= c + f { 1 } else { 0 }).into()
        },
        "point_in_circle" => ((c - a).hypot(d - b) <= e).into(),
        "point_in_rectangle" => (c.min(e) <= a && a <= c.max(e) && d.min(f) <= b && b <= d.max(f)).into(),
        "point_in_triangle" => {
            let p = (a, b);
            let (v1, v2, v3) = ((c, d), (e, f), (args.real(6), args.real(7)));
            let sides = [cross(v1, v2, p), cross(v2, v3, p), cross(v3, v1, p)];
            (sides.iter().all(|&x| x >= 0.0) || sides.iter().all(|&x| x <= 0.0)).into()
        },
        "triangle_is_clockwise" => (cross((a, b), (c, d), (e, f)) > 0.0).into(),
        "box_distance" => {
            let (x2, y2) = (args.real(6), args.real(7));
            if args.len() == 6 {
                (a - a.clamp(c.min(e), c.max(e))).hypot(b - b.clamp(d.min(f), d.max(f))).into()
            } else {
                (a.min(c) - e.max(x2)).max(e.min(x2) - a.max(c)).max(0.0)
                    .hypot((b.min(d) - f.max(y2)).max(f.min(y2) - b.max(d)).max(0.0)).into()
            }
        },
        "point_line_distance" => {
            let (dx, dy) = (e - c, f - d);
            let len = dx.hypot(dy);
            (if len == 0.0 { (a - c).hypot(b - d) } else { (dx * (b - d) - dy * (a - c)).abs() / len }).into()
        },
        "dot_product_normalized" => normalized_dot([a, b, 0.0], [c, d, 0.0]).into(),
        "dot_product_3d_normalized" => normalized_dot([a, b, c], [d, e, f]).into(),
        // The native export returns zero. Keep the launcher-selected working directory.
        "set_working_directory" => 0.0.into(),
        "file_size" => fs::metadata(args.path()).map_or(-1.0, |meta| meta.len() as f64).into(),
        "file_get_timestamp" => fs::metadata(args.path()).and_then(|meta| meta.modified()).map_or(-1.0, |time| {
            let seconds = time.duration_since(UNIX_EPOCH)
                .map_or_else(|err| -err.duration().as_secs_f64(), |duration| duration.as_secs_f64());
            25569.0 + seconds / 86400.0
        }).into(),
        "file_create" => fs::OpenOptions::new().create(true).append(true).open(args.path()).is_ok().into(),
        "__gm82core_shortfn" => game.encode_system_path(args.path).into(),
        "__hrt_init" | "hrt_init" | "hrt_now" | "hrt_delta" => return game.externals.gm82.timer(name, args),
        "io_set_roomend_clear" => {
            game.externals.gm82.snapshot.legacy.roomend_clear = a != 0.0;
            true.into()
        },
        "date_get_current_timezone" => {
            let seconds = time::UtcOffset::current_local_offset().map_or(0, |offset| offset.whole_seconds());
            (f64::from(seconds) / 3600.0).into()
        },
        "sleep_ext" => {
            std::thread::sleep(Duration::from_secs_f64(a.clamp(0.0, 60_000.0) / 1000.0));
            true.into()
        },
        "include_file_count" => game.included_files.len().into(),
        "get_windows_version" | "win_ver" | "get_ram_usage" | "get_capslock" | "get_scrolllock"
        | "io_get_language" | "get_system_language" | "get_system_region" | "get_foreground_window" => system(name, args),
        _ => return None,
    })
}

fn difference(a: f64, b: f64) -> f64 {
    (a - b + 180.0).rem_euclid(360.0) - 180.0
}

fn pivot_position(x: f64, y: f64, degrees: f64) -> [f64; 2] {
    let (sin, cos) = degrees.to_radians().sin_cos();
    [x * cos + y * sin, y * cos - x * sin]
}

fn direction(yaw: f64, pitch: f64) -> [f64; 3] {
    let (sy, cy) = yaw.to_radians().sin_cos();
    let (sp, cp) = pitch.to_radians().sin_cos();
    [cy * cp, -sy * cp, sp]
}

fn normalized_dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    let length = |v: [f64; 3]| v[0].hypot(v[1]).hypot(v[2]);
    let (la, lb) = (length(a), length(b));
    if la == 0.0 || lb == 0.0 {
        return 0.0;
    }
    (a[0] / la) * (b[0] / lb) + (a[1] / la) * (b[1] / lb) + (a[2] / la) * (b[2] / lb)
}

fn cross(a: (f64, f64), b: (f64, f64), c: (f64, f64)) -> f64 {
    (b.0 - a.0) * (c.1 - a.1) - (b.1 - a.1) * (c.0 - a.0)
}

#[cfg(not(windows))]
fn system(_name: &str, args: Args<'_>) -> Value {
    args.default()
}

#[cfg(windows)]
fn system(name: &str, args: Args<'_>) -> Value {
    use std::ffi::c_void;

    #[repr(C)]
    struct Version {
        size: u32,
        major: u32,
        minor: u32,
        build: u32,
        platform: u32,
        service_pack: [u16; 128],
    }

    #[repr(C)]
    #[derive(Default)]
    struct ProcessMemory {
        size: u32,
        page_faults: u32,
        peak_working_set: usize,
        working_set: usize,
        peak_paged_pool: usize,
        paged_pool: usize,
        peak_nonpaged_pool: usize,
        nonpaged_pool: usize,
        pagefile: usize,
        peak_pagefile: usize,
    }

    #[link(name = "ntdll")]
    extern "system" { fn RtlGetVersion(version: *mut Version) -> i32; }
    #[link(name = "kernel32")]
    extern "system" {
        fn GetCurrentProcess() -> *mut c_void;
        fn GetUserDefaultLocaleName(buffer: *mut u16, size: i32) -> i32;
    }
    #[link(name = "user32")]
    extern "system" {
        fn GetKeyState(key: i32) -> i16;
        fn GetKeyboardLayout(thread: u32) -> usize;
        fn GetForegroundWindow() -> *mut c_void;
    }
    #[link(name = "psapi")]
    extern "system" {
        fn GetProcessMemoryInfo(process: *mut c_void, counters: *mut ProcessMemory, size: u32) -> i32;
    }

    match name {
        "get_windows_version" | "win_ver" => {
            let mut version = Version {
                size: std::mem::size_of::<Version>() as u32,
                major: 0, minor: 0, build: 0, platform: 0, service_pack: [0; 128],
            };
            if unsafe { RtlGetVersion(&mut version) } != 0 { return args.default(); }
            if args.returns_string() {
                format!("{}.{}.{}", version.major, version.minor, version.build).into()
            } else {
                (f64::from(version.major) + f64::from(version.minor) / 10.0).into()
            }
        },
        "get_ram_usage" => {
            let mut counters = ProcessMemory { size: std::mem::size_of::<ProcessMemory>() as u32, ..ProcessMemory::default() };
            if unsafe { GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, counters.size) } != 0 {
                counters.working_set.into()
            } else {
                0.into()
            }
        },
        "get_capslock" | "get_scrolllock" => (unsafe { GetKeyState(if name == "get_capslock" { 0x14 } else { 0x91 }) } & 1 != 0).into(),
        "get_foreground_window" => (unsafe { GetForegroundWindow() } as usize).into(),
        "io_get_language" | "get_system_language" | "get_system_region" => {
            if !args.returns_string() {
                return (unsafe { GetKeyboardLayout(0) } & 0xffff).into();
            }
            let mut locale = [0; 85];
            let len = unsafe { GetUserDefaultLocaleName(locale.as_mut_ptr(), locale.len() as i32) };
            let locale = String::from_utf16_lossy(&locale[..len.saturating_sub(1).max(0) as usize]);
            let mut parts = locale.split('-');
            if name == "get_system_region" {
                parts.next();
                parts.last().unwrap_or_default().into()
            } else {
                parts.next().unwrap_or_default().into()
            }
        },
        _ => args.default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pivot_position_rotates_offsets_in_gm_coordinates() {
        for (angle, expected) in [
            (0.0, [3.0, 4.0]),
            (90.0, [4.0, -3.0]),
            (-90.0, [-4.0, 3.0]),
            (180.0, [-3.0, -4.0]),
            (30.0, [4.598076211353316, 1.964101615137755]),
        ] {
            let actual = pivot_position(3.0, 4.0, angle);
            assert!((actual[0] - expected[0]).abs() < 1e-12, "{angle}: {actual:?}");
            assert!((actual[1] - expected[1]).abs() < 1e-12, "{angle}: {actual:?}");
        }
    }

    #[test]
    fn angular_math_wraps_and_normalizes() {
        assert_eq!(difference(5.0, 355.0), 10.0);
        assert_eq!(difference(355.0, 5.0), -10.0);
        assert_eq!(direction(0.0, 0.0), [1.0, 0.0, 0.0]);
        assert!(normalized_dot([1.0, 0.0, 0.0], direction(90.0, 0.0)).abs() < 1e-12);
        assert_eq!(normalized_dot([0.0; 3], [1.0; 3]), 0.0);
    }
}
