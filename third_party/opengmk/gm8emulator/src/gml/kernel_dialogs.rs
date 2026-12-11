use super::dialog_wide;
use std::{ffi::c_void, io, mem, ptr};

type Handle = *mut c_void;
type DialogProc = unsafe extern "system" fn(Handle, u32, usize, isize) -> isize;

const ID_OK: u16 = 1;
const ID_CANCEL: u16 = 2;
const ID_EDIT: u16 = 100;

#[repr(C)]
struct Point {
    x: i32,
    y: i32,
}

#[repr(C)]
struct OpenFileName {
    size: u32,
    owner: Handle,
    instance: Handle,
    filter: *const u16,
    custom_filter: *mut u16,
    max_custom_filter: u32,
    filter_index: u32,
    file: *mut u16,
    max_file: u32,
    file_title: *mut u16,
    max_file_title: u32,
    initial_dir: *const u16,
    title: *const u16,
    flags: u32,
    file_offset: u16,
    extension_offset: u16,
    default_extension: *const u16,
    custom_data: isize,
    hook: Option<DialogProc>,
    template_name: *const u16,
    reserved: Handle,
    reserved_flags: u32,
    flags_ex: u32,
}

#[link(name = "comdlg32")]
extern "system" {
    fn GetOpenFileNameW(data: *mut OpenFileName) -> i32;
    fn GetSaveFileNameW(data: *mut OpenFileName) -> i32;
}

#[link(name = "kernel32")]
extern "system" {
    fn GetModuleHandleW(name: *const u16) -> Handle;
}

#[link(name = "user32")]
extern "system" {
    fn DialogBoxIndirectParamW(instance: Handle, template: *const u32, owner: Handle, proc: DialogProc, arg: isize) -> isize;
    #[cfg_attr(target_pointer_width = "32", link_name = "SetWindowLongW")]
    fn SetWindowLongPtrW(window: Handle, index: i32, value: isize) -> isize;
    #[cfg_attr(target_pointer_width = "32", link_name = "GetWindowLongW")]
    fn GetWindowLongPtrW(window: Handle, index: i32) -> isize;
    fn EndDialog(window: Handle, result: isize) -> i32;
    fn SetDlgItemTextW(window: Handle, item: i32, value: *const u16) -> i32;
    fn GetDlgItem(window: Handle, item: i32) -> Handle;
    fn GetWindowTextLengthW(window: Handle) -> i32;
    fn GetWindowTextW(window: Handle, text: *mut u16, max: i32) -> i32;
    fn CreatePopupMenu() -> Handle;
    fn AppendMenuW(menu: Handle, flags: u32, item: usize, text: *const u16) -> i32;
    fn TrackPopupMenu(menu: Handle, flags: u32, x: i32, y: i32, reserved: i32, owner: Handle, rect: *const c_void) -> u32;
    fn DestroyMenu(menu: Handle) -> i32;
    fn GetCursorPos(point: *mut Point) -> i32;
}

struct Input {
    default: Vec<u16>,
    answer: Option<String>,
}

unsafe extern "system" fn input_proc(window: Handle, message: u32, wparam: usize, lparam: isize) -> isize {
    const GWLP_USERDATA: i32 = -21;
    const WM_INITDIALOG: u32 = 0x0110;
    const WM_COMMAND: u32 = 0x0111;
    const WM_CLOSE: u32 = 0x0010;
    if message == WM_INITDIALOG {
        SetWindowLongPtrW(window, GWLP_USERDATA, lparam);
        let state = &*(lparam as *const Input);
        SetDlgItemTextW(window, i32::from(ID_EDIT), state.default.as_ptr());
        return 1;
    }
    if message == WM_CLOSE {
        EndDialog(window, 0);
        return 1;
    }
    if message == WM_COMMAND {
        match wparam as u16 {
            ID_OK => {
                let state = GetWindowLongPtrW(window, GWLP_USERDATA) as *mut Input;
                if let Some(state) = state.as_mut() {
                    let edit = GetDlgItem(window, i32::from(ID_EDIT));
                    let capacity = GetWindowTextLengthW(edit).clamp(0, 32767) + 1;
                    let mut text = vec![0; capacity as usize];
                    let length = GetWindowTextW(edit, text.as_mut_ptr(), capacity).max(0) as usize;
                    state.answer = Some(String::from_utf16_lossy(&text[..length]));
                }
                EndDialog(window, 1);
                return 1;
            },
            ID_CANCEL => {
                EndDialog(window, 0);
                return 1;
            },
            _ => (),
        }
    }
    0
}

fn input_template(title: &str, prompt: &str) -> Vec<u32> {
    fn word_pair(out: &mut Vec<u16>, value: u32) {
        out.extend([value as u16, (value >> 16) as u16]);
    }

    // DLGTEMPLATE followed by menu, class, title and font.
    let mut words = Vec::new();
    word_pair(&mut words, 0x80c8_08c0); // Popup, caption, system menu, modal frame, centered, set font.
    word_pair(&mut words, 0);
    words.extend([4, 0, 0, 244, 103, 0, 0]);
    words.extend(dialog_wide(title));
    words.push(9);
    words.extend(dialog_wide("Segoe UI"));
    for (style, position, id, class, label) in [
        (0x5000_0080, [8, 8, 228, 43], 0xffff, 0x82, prompt),
        (0x5081_0080, [8, 53, 228, 14], ID_EDIT, 0x81, ""),
        (0x5001_0001, [129, 77, 50, 14], ID_OK, 0x80, "OK"),
        (0x5001_0000, [186, 77, 50, 14], ID_CANCEL, 0x80, "Cancel"),
    ] {
        if words.len() % 2 != 0 {
            words.push(0);
        }
        word_pair(&mut words, style);
        word_pair(&mut words, 0);
        words.extend(position);
        words.extend([id, 0xffff, class]);
        words.extend(dialog_wide(label));
        words.push(0); // No creation data.
    }
    words.chunks(2).map(|pair| u32::from(pair[0]) | (u32::from(*pair.get(1).unwrap_or(&0)) << 16)).collect()
}

pub(super) fn input(owner: Handle, title: &str, prompt: &str, default: &str) -> Option<String> {
    let template = input_template(title, prompt);
    let mut state = Input { default: dialog_wide(default), answer: None };
    let result = unsafe {
        DialogBoxIndirectParamW(GetModuleHandleW(ptr::null()), template.as_ptr(), owner, input_proc,
                               (&mut state as *mut Input) as isize)
    };
    if result == 1 { state.answer } else { None }
}

pub(super) fn menu(owner: Handle, text: &str, pos: Option<(i32, i32)>) -> Option<u32> {
    let mut point = Point { x: 0, y: 0 };
    unsafe {
        if let Some((x, y)) = pos {
            point = Point { x, y };
        } else if GetCursorPos(&mut point) == 0 {
            return None;
        }
        let menu = CreatePopupMenu();
        if menu.is_null() {
            return None;
        }
        let mut complete = true;
        for (index, item) in text.split('|').enumerate() {
            complete = if item == "-" {
                AppendMenuW(menu, 0x0800, 0, ptr::null()) != 0
            } else {
                AppendMenuW(menu, 0, index + 1, dialog_wide(item).as_ptr()) != 0
            };
            if !complete {
                break;
            }
        }
        // TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
        let result = if complete { TrackPopupMenu(menu, 0x0182, point.x, point.y, 0, owner, ptr::null()) } else { 0 };
        DestroyMenu(menu);
        (result != 0).then_some(result)
    }
}

fn file_filter(filter: &str) -> Vec<u16> {
    let pairs: Vec<_> = filter.trim_end_matches('|').split('|').collect();
    let default = ["All files", "*.*"];
    let mut wide = Vec::new();
    for pair in if pairs.len() >= 2 && pairs.len() % 2 == 0 { &pairs } else { &default[..] } {
        wide.extend(dialog_wide(pair));
    }
    wide.push(0);
    wide
}

pub(super) fn file(owner: Handle, filter: &str, name: &str, save: bool) -> io::Result<Option<String>> {
    let filter = file_filter(filter);
    let mut file = vec![0; 32768];
    let name = dialog_wide(name);
    if name.len() <= file.len() {
        file[..name.len()].copy_from_slice(&name);
    }
    let directory = std::env::current_dir()?;
    let mut data = OpenFileName {
        size: mem::size_of::<OpenFileName>() as u32,
        owner,
        filter: filter.as_ptr(),
        filter_index: 1,
        file: file.as_mut_ptr(),
        max_file: file.len() as u32,
        // OFN_EXPLORER | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR
        // Plus OFN_OVERWRITEPROMPT or OFN_FILEMUSTEXIST.
        flags: 0x0008_0808 | if save { 0x0002 } else { 0x1000 },
        // The remaining fields are optional null pointers and zero integers.
        ..unsafe { mem::zeroed() }
    };
    let result = unsafe {
        if save { GetSaveFileNameW(&mut data) } else { GetOpenFileNameW(&mut data) }
    };
    // GetOpenFileNameW can change the process directory despite OFN_NOCHANGEDIR.
    if std::env::current_dir().as_ref().ok() != Some(&directory) {
        std::env::set_current_dir(directory)?;
    }
    Ok((result != 0).then(|| {
        let end = file.iter().position(|&unit| unit == 0).unwrap_or(file.len());
        String::from_utf16_lossy(&file[..end])
    }))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_filters_use_utf16_pairs_and_double_terminator() {
        assert_eq!(file_filter("图片|*.png|"), "图片\0*.png\0\0".encode_utf16().collect::<Vec<_>>());
        assert_eq!(file_filter(""), "All files\0*.*\0\0".encode_utf16().collect::<Vec<_>>());
    }

    #[test]
    fn dialog_contains_text_and_four_controls() {
        let template = input_template("窗口", "中文提示");
        assert_eq!(template[2] & 0xffff, 4);
        let units: Vec<_> = template.iter().flat_map(|&word| [word as u16, (word >> 16) as u16]).collect();
        let prompt: Vec<_> = "中文提示".encode_utf16().collect();
        assert!(units.windows(prompt.len()).any(|words| words == prompt.as_slice()));
    }
}
