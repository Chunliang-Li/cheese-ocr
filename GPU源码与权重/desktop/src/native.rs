// Win32 operations for the explicit desktop commands. No initialization hooks.
use std::{
    fs::{self, OpenOptions},
    io::{self, Write},
    mem::{self, size_of},
    path::Path,
    ptr::{self, null, null_mut},
    slice,
    sync::{
        atomic::{AtomicBool, Ordering},
        mpsc, Arc, Mutex,
    },
    thread,
    time::Duration,
};
use windows_sys::{
    core::w,
    Win32::{
        Foundation::{GlobalFree, HGLOBAL, HINSTANCE, HWND, LPARAM, LRESULT, POINT, RECT, WPARAM},
        Graphics::{Dwm::DwmFlush, Gdi::*},
        System::{
            DataExchange::{
                CloseClipboard, EmptyClipboard, GetClipboardData, OpenClipboard, SetClipboardData,
            },
            LibraryLoader::GetModuleHandleW,
            Memory::{
                GlobalAlloc, GlobalLock, GlobalSize, GlobalUnlock, GMEM_MOVEABLE, GMEM_ZEROINIT,
            },
            Ole::{CF_DIB, CF_DIBV5, CF_UNICODETEXT},
            Threading::GetCurrentThreadId,
        },
        UI::{HiDpi::*, Input::KeyboardAndMouse::*, WindowsAndMessaging::*},
    },
};

fn last_error(context: &str) -> String {
    format!("{context}：{}", io::Error::last_os_error())
}

// Capture and clipboard images share a simple BI_RGB/BGRX output. The signed height
// retains the original scan direction and avoids an extra full-frame row reversal.
const MAX_PIXELS: u64 = 100_000_000;
const BI_ALPHA_BITFIELDS: u32 = 6;
const BAD_IMAGE: &str = "剪贴板中的图片数据不完整或格式异常，请重新复制图片";
const UNSUPPORTED: &str = "暂不支持这种剪贴板图片格式，请复制位图或使用截图";

fn byte_len(width: i32, height: i32) -> Result<usize, String> {
    if width <= 0 || height == 0 {
        return Err("图片尺寸无效".into());
    }
    let pixels = width as u64 * u64::from(height.unsigned_abs());
    if pixels > MAX_PIXELS {
        return Err("图片超过一亿像素，请缩小范围后重试".into());
    }
    Ok((pixels * 4) as usize)
}

fn write_bmp(mut out: impl Write, width: i32, height: i32, pixels: &[u8]) -> io::Result<()> {
    let mut header = [0u8; 54];
    let size = pixels.len() as u32;
    header[..2].copy_from_slice(b"BM");
    header[2..6].copy_from_slice(&(54 + size).to_le_bytes());
    header[10..14].copy_from_slice(&54u32.to_le_bytes());
    header[14..18].copy_from_slice(&40u32.to_le_bytes());
    header[18..22].copy_from_slice(&width.to_le_bytes());
    header[22..26].copy_from_slice(&height.to_le_bytes());
    header[26..28].copy_from_slice(&1u16.to_le_bytes());
    header[28..30].copy_from_slice(&32u16.to_le_bytes());
    header[34..38].copy_from_slice(&size.to_le_bytes());
    out.write_all(&header)?;
    out.write_all(pixels)
}

fn save(dest: &Path, width: i32, height: i32, pixels: &[u8]) -> Result<(), String> {
    if pixels.len() != byte_len(width, height)? {
        return Err("图片数据长度与尺寸不一致".into());
    }
    let file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(dest)
        .map_err(|e| format!("无法新建图片文件：{e}"))?;
    if let Err(e) = write_bmp(file, width, height, pixels) {
        let _ = fs::remove_file(dest);
        return Err(format!("写入图片文件失败：{e}"));
    }
    Ok(())
}

// Clipboard DIBs are untrusted packed bytes, not aligned Rust structures. Parse
// bounds before accessing pixels, and never follow a V5 linked color profile.
struct Image {
    width: i32,
    height: i32,
    pixels: Vec<u8>,
}

fn dword(data: &[u8], at: usize) -> Result<u32, String> {
    let bytes = data.get(at..at + 4).ok_or(BAD_IMAGE)?;
    Ok(u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
}

fn decode_dib(data: &[u8]) -> Result<Image, String> {
    let header = dword(data, 0)? as usize;
    if !matches!(header, 40 | 52 | 56 | 108 | 124) {
        return Err(UNSUPPORTED.into());
    }
    if data.len() < header || data[12..14] != [1, 0] {
        return Err(BAD_IMAGE.into());
    }
    let width = dword(data, 4)? as i32;
    let height = dword(data, 8)? as i32;
    let size = byte_len(width, height)?;
    let bpp = u16::from_le_bytes([data[14], data[15]]) as usize;
    let compression = dword(data, 16)?;
    let mut offset = header;
    // Channels are ordered blue, green, red, matching the output scanline.
    let masks = match (compression, bpp) {
        (BI_RGB, 1 | 4 | 8 | 24 | 32) => [0xff, 0xff00, 0xff0000],
        (BI_RGB, 16) => [0x1f, 0x3e0, 0x7c00],
        (BI_BITFIELDS | BI_ALPHA_BITFIELDS, 16 | 32) => {
            // BITMAPINFOHEADER stores masks after the header, V2+ in it.
            let end = if compression == BI_BITFIELDS { 52 } else { 56 };
            if header == 40 {
                offset = end;
            } else if header < end {
                return Err(BAD_IMAGE.into());
            }
            [dword(data, 48)?, dword(data, 44)?, dword(data, 40)?]
        }
        _ => return Err(UNSUPPORTED.into()),
    };
    let mut used = 0u32;
    for mask in masks {
        if mask == 0 || mask & used != 0 || (bpp == 16 && mask > 0xffff) {
            return Err(BAD_IMAGE.into());
        }
        let bits = mask >> mask.trailing_zeros();
        if bits & bits.wrapping_add(1) != 0 {
            return Err(BAD_IMAGE.into());
        }
        used |= mask;
    }
    let colors = dword(data, 32)? as usize;
    let max_colors = if bpp <= 8 { 1 << bpp } else { 65_536 };
    if colors > max_colors {
        return Err(BAD_IMAGE.into());
    }
    let colors = if bpp <= 8 && colors == 0 {
        max_colors
    } else {
        colors
    };
    let palette = data.get(offset..offset + colors * 4).ok_or(BAD_IMAGE)?;
    offset += palette.len();
    let stride = (width as usize * bpp).div_ceil(32) * 4;
    let bytes = stride * height.unsigned_abs() as usize;
    if header == 124 {
        let at = dword(data, 112)? as usize;
        let len = dword(data, 116)? as usize;
        if len != 0 {
            let end = at
                .checked_add(len)
                .filter(|n| *n <= data.len())
                .ok_or(BAD_IMAGE)?;
            if at == offset {
                offset = end;
            } else if at < offset + bytes {
                return Err(BAD_IMAGE.into());
            }
        }
    }
    let payload = data.get(offset..).ok_or(BAD_IMAGE)?;
    let declared = dword(data, 20)? as usize;
    // BI_RGB may omit the length. Otherwise reject a truncated payload even
    // if the allocation contains enough trailing padding for the last row.
    if declared != 0 && !(bytes..=payload.len()).contains(&declared) {
        return Err(BAD_IMAGE.into());
    }
    let src = payload.get(..bytes).ok_or(BAD_IMAGE)?;
    let mut pixels = Vec::new();
    pixels
        .try_reserve_exact(size)
        .map_err(|_| "图片过大，内存不足")?;
    if bpp == 32 && masks == [0xff, 0xff00, 0xff0000] {
        // BI_RGB treats the fourth byte as unused. In particular, alpha=0 does
        // not mean a transparent screenshot, and must not blank out the image.
        pixels.extend_from_slice(src);
    } else {
        for row in src.chunks_exact(stride) {
            for x in 0..width as usize {
                let bgr = match bpp {
                    1 | 4 | 8 => {
                        let bit = x * bpp;
                        let idx = (row[bit / 8] >> (8 - bpp - bit % 8)) as usize & ((1 << bpp) - 1);
                        let rgb = palette.get(idx * 4..idx * 4 + 3).ok_or(BAD_IMAGE)?;
                        [rgb[0], rgb[1], rgb[2]]
                    }
                    24 => [row[x * 3], row[x * 3 + 1], row[x * 3 + 2]],
                    _ => {
                        let raw = if bpp == 16 {
                            u16::from_le_bytes([row[x * 2], row[x * 2 + 1]]) as u32
                        } else {
                            dword(row, x * 4)?
                        };
                        masks.map(|mask| {
                            let shift = mask.trailing_zeros();
                            let max = (mask >> shift) as u64;
                            let channel = ((raw & mask) >> shift) as u64;
                            ((channel * 255 + max / 2) / max) as u8
                        })
                    }
                };
                pixels.extend_from_slice(&[bgr[0], bgr[1], bgr[2], 0]);
            }
        }
    }
    Ok(Image {
        width,
        height,
        pixels,
    })
}

struct Window(HWND);
impl Drop for Window {
    fn drop(&mut self) {
        unsafe {
            DestroyWindow(self.0);
        }
    }
}

struct Clipboard;
impl Clipboard {
    fn open(owner: HWND) -> Result<Self, String> {
        for attempt in 0..8 {
            if attempt != 0 {
                thread::sleep(Duration::from_millis(12));
            }
            if unsafe { OpenClipboard(owner) } != 0 {
                return Ok(Self);
            }
        }
        Err(last_error("剪贴板正在被占用，请稍后重试"))
    }
}
impl Drop for Clipboard {
    fn drop(&mut self) {
        unsafe {
            CloseClipboard();
        }
    }
}

struct GlobalBlock(HGLOBAL);
impl Drop for GlobalBlock {
    fn drop(&mut self) {
        unsafe {
            GlobalFree(self.0);
        }
    }
}

struct Unlock(HGLOBAL);
impl Drop for Unlock {
    fn drop(&mut self) {
        unsafe {
            GlobalUnlock(self.0);
        }
    }
}

fn clipboard_image() -> Result<Image, String> {
    let _clipboard = Clipboard::open(null_mut())?;
    let mut error = "剪贴板中没有位图，请先复制一张图片".to_string();
    // Windows can synthesize CF_DIB from CF_BITMAP. Only the clipboard owns
    // these handles. Unlock each candidate before requesting another format.
    for format in [CF_DIB, CF_DIBV5] {
        unsafe {
            let handle = GetClipboardData(format.into());
            if handle.is_null() {
                continue;
            }
            let size = GlobalSize(handle);
            if !(40..=512 * 1024 * 1024).contains(&size) {
                error = "剪贴板图片过大或数据不完整".into();
                continue;
            }
            let data = GlobalLock(handle);
            if data.is_null() {
                error = last_error("读取剪贴板图片失败");
                continue;
            }
            let _unlock = Unlock(handle);
            match decode_dib(slice::from_raw_parts(data.cast::<u8>(), size)) {
                Ok(image) => return Ok(image),
                Err(e) => error = e,
            }
        }
    }
    Err(error)
}

/// Read only an explicitly requested image. Never empty or update the clipboard.
pub fn paste(dest: &Path) -> Result<(), String> {
    let image = clipboard_image()?;
    save(dest, image.width, image.height, &image.pixels)
}

fn utf16_text(text: &str) -> Result<Vec<u16>, String> {
    if text.contains('\0') {
        return Err("文字中含有空字符，无法完整复制".into());
    }
    Ok(text.encode_utf16().chain([0]).collect())
}

/// Copy the exact text (including combining marks) without delayed rendering.
pub fn copy_text(s: &str) -> Result<(), String> {
    let text = utf16_text(s)?;
    unsafe {
        let handle = GlobalAlloc(GMEM_MOVEABLE | GMEM_ZEROINIT, text.len() * size_of::<u16>());
        if handle.is_null() {
            return Err(last_error("无法分配剪贴板内存"));
        }
        let block = GlobalBlock(handle);
        {
            let data = GlobalLock(handle);
            if data.is_null() {
                return Err(last_error("无法写入剪贴板内存"));
            }
            let _unlock = Unlock(handle);
            ptr::copy_nonoverlapping(text.as_ptr(), data.cast::<u16>(), text.len());
        }
        // EmptyClipboard requires a non-null owner for SetClipboardData. A
        // message-only STATIC is local to this operation and is never shown.
        let hwnd = CreateWindowExW(
            0,
            w!("STATIC"),
            null(),
            0,
            0,
            0,
            0,
            0,
            HWND_MESSAGE,
            null_mut(),
            GetModuleHandleW(null()),
            null(),
        );
        if hwnd.is_null() {
            return Err(last_error("无法创建剪贴板窗口"));
        }
        let _owner = Window(hwnd);
        let _clipboard = Clipboard::open(hwnd)?;
        if EmptyClipboard() == 0 || SetClipboardData(CF_UNICODETEXT.into(), handle).is_null() {
            return Err(last_error("复制文字失败"));
        }
        mem::forget(block); // ownership passed to the system
    }
    Ok(())
}

const CANCELLED: &str = "已取消截图";
const CLASS_NAME: *const u16 = w!("cheese-ocr.NativeSelection.v1");
const HINT: *const u16 = w!("拖动框选识别区域　·　Esc 或右键取消");
const CLEAR: u32 = 0x00ff00ff; // Color key, not an actual screen snapshot.
static SELECTING: Mutex<()> = Mutex::new(());
thread_local! {
    static PREVIEW: std::cell::Cell<Option<RECT>> = const { std::cell::Cell::new(None) };
    static CANCEL_REQUESTED: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

fn same_bounds(a: RECT, b: RECT) -> bool {
    (a.left, a.top, a.right, a.bottom) == (b.left, b.top, b.right, b.bottom)
}

fn selection(screen: RECT, a: POINT, b: POINT) -> Option<RECT> {
    // MSG.pt uses signed desktop coordinates. Keep the end pixel inclusive
    // during the drag, then convert to the exclusive right/bottom of a RECT.
    let r = RECT {
        left: a.x.min(b.x).max(screen.left),
        top: a.y.min(b.y).max(screen.top),
        right: a.x.max(b.x).saturating_add(1).min(screen.right),
        bottom: a.y.max(b.y).saturating_add(1).min(screen.bottom),
    };
    if r.right.saturating_sub(r.left) < 2
        || r.bottom.saturating_sub(r.top) < 2
        || same_bounds(r, screen)
    {
        return None;
    }
    Some(r)
}

struct GdiObject(HGDIOBJ);
impl Drop for GdiObject {
    fn drop(&mut self) {
        unsafe {
            DeleteObject(self.0);
        }
    }
}

unsafe fn paint_hint(hwnd: HWND, dc: HDC) {
    let mut bounds = RECT::default();
    GetClientRect(hwnd, &mut bounds);
    let brush = GetStockObject(DC_BRUSH);
    SetDCBrushColor(dc, 0x00262424); // #242426
    FillRect(dc, &bounds, brush);
    let font = CreateFontW(
        -(bounds.bottom / 3),
        0,
        0,
        0,
        FW_NORMAL as i32,
        0,
        0,
        0,
        DEFAULT_CHARSET.into(),
        0,
        0,
        CLEARTYPE_QUALITY.into(),
        0,
        w!("Microsoft YaHei UI"),
    );
    let old = if font.is_null() {
        null_mut()
    } else {
        SelectObject(dc, font)
    };
    SetBkMode(dc, TRANSPARENT as i32);
    SetTextColor(dc, 0x00ffffff);
    DrawTextW(
        dc,
        HINT,
        -1,
        &mut bounds,
        DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
    );
    if !old.is_null() {
        SelectObject(dc, old);
    }
    if !font.is_null() {
        DeleteObject(font);
    }
}

unsafe extern "system" fn selector_proc(hwnd: HWND, msg: u32, wp: WPARAM, lp: LPARAM) -> LRESULT {
    match msg {
        WM_PAINT => {
            let mut paint = PAINTSTRUCT::default();
            let dc = BeginPaint(hwnd, &mut paint);
            if !dc.is_null() {
                if GetWindowLongW(hwnd, GWL_EXSTYLE) as u32 & WS_EX_NOACTIVATE != 0 {
                    paint_hint(hwnd, dc);
                } else {
                    let brush = GetStockObject(DC_BRUSH);
                    SetDCBrushColor(dc, 0x00150d04);
                    FillRect(dc, &paint.rcPaint, brush);
                    if let Some(mut region) = PREVIEW.get() {
                        SetDCBrushColor(dc, CLEAR);
                        FillRect(dc, &region, brush);
                        for color in [0x00ffffff, 0x0005bfff] {
                            InflateRect(&mut region, 1, 1);
                            SetDCBrushColor(dc, color);
                            FrameRect(dc, &region, brush);
                        }
                    }
                }
                EndPaint(hwnd, &paint);
            }
            0
        }
        WM_ERASEBKGND => 1,
        WM_KILLFOCUS | WM_CLOSE | WM_DISPLAYCHANGE | WM_CANCELMODE | WM_CAPTURECHANGED => {
            // A queued button-up can precede WM_QUIT. Latch cancellation now.
            CANCEL_REQUESTED.set(true);
            PostQuitMessage(0);
            0
        }
        _ => DefWindowProcW(hwnd, msg, wp, lp),
    }
}

struct SelectorClass(HINSTANCE);
impl Drop for SelectorClass {
    fn drop(&mut self) {
        unsafe {
            UnregisterClassW(CLASS_NAME, self.0);
        }
    }
}

unsafe fn show_hint(owner: HWND, instance: HINSTANCE) -> Result<Window, String> {
    let mut cursor = POINT::default();
    GetCursorPos(&mut cursor);
    let monitor = MonitorFromPoint(cursor, MONITOR_DEFAULTTONEAREST);
    let mut info = MONITORINFO {
        cbSize: size_of::<MONITORINFO>() as u32,
        ..Default::default()
    };
    if GetMonitorInfoW(monitor, &mut info) == 0 {
        return Err(last_error("无法获取显示器位置"));
    }
    let work = info.rcWork;
    let center = work.left + (work.right - work.left) / 2;
    // A click-through label on the cursor monitor. Hide it on mouse-down so
    // it never obscures the area being selected, even along the top edge.
    let hwnd = CreateWindowExW(
        WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW,
        CLASS_NAME,
        HINT,
        WS_POPUP,
        center,
        work.top,
        1,
        1,
        owner,
        null_mut(),
        instance,
        null(),
    );
    if hwnd.is_null() {
        return Err(last_error("无法创建截图提示"));
    }
    let hint = Window(hwnd);
    let dpi = GetDpiForWindow(hwnd).max(96) as i32;
    let width = (352 * dpi / 96).min(work.right - work.left);
    if SetLayeredWindowAttributes(hwnd, 0, 247, LWA_ALPHA) == 0
        || SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            center - width / 2,
            work.top + 24 * dpi / 96,
            width,
            48 * dpi / 96,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        ) == 0
    {
        return Err(last_error("无法显示截图提示"));
    }
    Ok(hint)
}

unsafe fn virtual_screen() -> Result<RECT, String> {
    let left = GetSystemMetrics(SM_XVIRTUALSCREEN);
    let top = GetSystemMetrics(SM_YVIRTUALSCREEN);
    let width = GetSystemMetrics(SM_CXVIRTUALSCREEN);
    let height = GetSystemMetrics(SM_CYVIRTUALSCREEN);
    if width <= 0 || height <= 0 {
        return Err("无法确定显示器范围".into());
    }
    Ok(RECT {
        left,
        top,
        right: left + width,
        bottom: top + height,
    })
}

unsafe fn choose_region(screen: RECT) -> Result<RECT, String> {
    let instance = GetModuleHandleW(null());
    let class = WNDCLASSW {
        lpfnWndProc: Some(selector_proc),
        hInstance: instance,
        hCursor: LoadCursorW(null_mut(), IDC_CROSS),
        lpszClassName: CLASS_NAME,
        ..Default::default()
    };
    if RegisterClassW(&class) == 0 {
        return Err(last_error("无法注册截图窗口"));
    }
    let _class = SelectorClass(instance);
    let hwnd = CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
        CLASS_NAME,
        HINT,
        WS_POPUP,
        screen.left,
        screen.top,
        screen.right - screen.left,
        screen.bottom - screen.top,
        null_mut(),
        null_mut(),
        instance,
        null(),
    );
    if hwnd.is_null() {
        return Err(last_error("无法创建截图窗口"));
    }
    let _overlay = Window(hwnd);
    if SetLayeredWindowAttributes(hwnd, CLEAR, 104, LWA_ALPHA | LWA_COLORKEY) == 0 {
        return Err(last_error("无法显示截图遮罩"));
    }
    ShowWindow(hwnd, SW_SHOW);
    SetForegroundWindow(hwnd);
    SetFocus(hwnd);
    if GetForegroundWindow() != hwnd || GetFocus() != hwnd {
        return Err("无法激活截图窗口，请返回工作台后重试".into());
    }
    UpdateWindow(hwnd);
    let hint = show_hint(hwnd, instance)?;
    let mut origin = None;
    let mut msg = MSG::default();
    loop {
        match GetMessageW(&mut msg, null_mut(), 0, 0) {
            -1 => return Err(last_error("读取截图操作失败")),
            0 => return Err(CANCELLED.into()),
            _ => {}
        }
        if CANCEL_REQUESTED.get() {
            return Err(CANCELLED.into());
        }
        if msg.hwnd == hwnd {
            match msg.message {
                WM_KEYDOWN | WM_SYSKEYDOWN if msg.wParam == VK_ESCAPE as usize => {
                    return Err(CANCELLED.into())
                }
                WM_RBUTTONDOWN => return Err(CANCELLED.into()),
                WM_LBUTTONDOWN => {
                    ShowWindow(hint.0, SW_HIDE);
                    SetCapture(hwnd);
                    if GetCapture() != hwnd {
                        return Err("无法开始框选，请重试".into());
                    }
                    origin = Some(msg.pt);
                }
                WM_MOUSEMOVE | WM_LBUTTONUP if origin.is_some() => {
                    if GetCapture() != hwnd || GetForegroundWindow() != hwnd {
                        return Err(CANCELLED.into());
                    }
                    let selected = origin.and_then(|a| selection(screen, a, msg.pt));
                    if msg.message == WM_LBUTTONUP {
                        ReleaseCapture();
                        return selected.ok_or_else(|| CANCELLED.into());
                    }
                    let preview = selected.map(|mut r| {
                        OffsetRect(&mut r, -screen.left, -screen.top);
                        r
                    });
                    // Only invalidate the old and new rectangle, not every display.
                    for mut r in [PREVIEW.replace(preview), preview].into_iter().flatten() {
                        InflateRect(&mut r, 2, 2);
                        InvalidateRect(hwnd, &r, 0);
                    }
                }
                _ => {}
            }
        }
        DispatchMessageW(&msg);
    }
}

struct ScreenDc(HDC);
impl Drop for ScreenDc {
    fn drop(&mut self) {
        unsafe {
            ReleaseDC(null_mut(), self.0);
        }
    }
}

struct MemoryDc(HDC);
impl Drop for MemoryDc {
    fn drop(&mut self) {
        unsafe {
            DeleteDC(self.0);
        }
    }
}

unsafe fn capture_region(dest: &Path, screen: RECT, region: RECT) -> Result<(), String> {
    let width = region.right - region.left;
    let height = region.bottom - region.top;
    let len = byte_len(width, height)?;
    // The overlay and its owned hint have already been destroyed. Do not copy
    // stale compositor contents or use any fallback to a full-screen snapshot.
    if DwmFlush() < 0 {
        return Err("显示器尚未就绪，请重新截图".into());
    }
    if !same_bounds(screen, virtual_screen()?) {
        return Err("显示器布局已变化，请重新框选".into());
    }
    let dc = GetDC(null_mut());
    if dc.is_null() {
        return Err(last_error("无法获取屏幕绘图设备"));
    }
    let _screen = ScreenDc(dc);
    let info = BITMAPINFO {
        bmiHeader: BITMAPINFOHEADER {
            biSize: size_of::<BITMAPINFOHEADER>() as u32,
            biWidth: width,
            biHeight: height,
            biPlanes: 1,
            biBitCount: 32,
            biCompression: BI_RGB,
            ..Default::default()
        },
        ..Default::default()
    };
    let mut bits = null_mut();
    let bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
    if bitmap.is_null() {
        return Err(last_error("无法分配截图位图"));
    }
    let _bitmap = GdiObject(bitmap);
    if bits.is_null() {
        return Err("截图缓冲区不可用".into());
    }
    // Initialize gaps for irregular multi-monitor layouts.
    ptr::write_bytes(bits.cast::<u8>(), 0, len);
    let mem_dc = CreateCompatibleDC(dc);
    if mem_dc.is_null() {
        return Err(last_error("无法分配截图绘图设备"));
    }
    let _memory = MemoryDc(mem_dc);
    let old = SelectObject(mem_dc, bitmap);
    if old.is_null() {
        return Err(last_error("无法选择截图位图"));
    }
    let copied = BitBlt(
        mem_dc,
        0,
        0,
        width,
        height,
        dc,
        region.left,
        region.top,
        SRCCOPY | CAPTUREBLT,
    );
    let flushed = GdiFlush();
    SelectObject(mem_dc, old);
    if copied == 0 || flushed == 0 {
        return Err("读取框选区域失败，请重新截图".into());
    }
    // DIB memory is valid until _bitmap drops, after the memory DC.
    save(
        dest,
        width,
        height,
        slice::from_raw_parts(bits.cast::<u8>(), len),
    )
}

/// Blocking command. A private Win32 queue prevents WM_QUIT/DPI settings from
/// leaking into a Tauri event loop or a reused worker. Call off the UI thread.
pub fn capture(dest: &Path) -> Result<(), String> {
    let _active = SELECTING
        .try_lock()
        .map_err(|_| "已有截图正在进行，请先完成或取消框选")?;
    thread::scope(|scope| {
        thread::Builder::new()
            .name("lingocr-selector".into())
            .spawn_scoped(scope, || unsafe {
                if SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
                    .is_null()
                    && SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE)
                        .is_null()
                {
                    return Err(last_error("无法设置截图缩放比例"));
                }
                let screen = virtual_screen()?;
                let region = choose_region(screen)?;
                capture_region(dest, screen, region)
            })
            .map_err(|e| format!("启动截图线程失败：{e}"))?
            .join()
            .map_err(|_| "截图线程意外退出")?
    })
}

const CAPTURE_ID: i32 = 0x4c01;
const PASTE_ID: i32 = 0x4c02;
const MODS: u32 = MOD_CONTROL | MOD_ALT;

struct Registered(i32);
impl Registered {
    fn new(id: i32, key: u16, label: &str) -> Result<Self, String> {
        if unsafe { RegisterHotKey(null_mut(), id, MODS | MOD_NOREPEAT, key.into()) } == 0 {
            let err = io::Error::last_os_error();
            return Err(format!(
                "无法注册快捷键 Ctrl+Alt+{label}，可能已被占用：{err}"
            ));
        }
        Ok(Self(id))
    }
}

impl Drop for Registered {
    fn drop(&mut self) {
        unsafe {
            UnregisterHotKey(null_mut(), self.0);
        }
    }
}

fn register_keys() -> Result<[Registered; 2], String> {
    // A failed second registration also releases the first one on this thread.
    let capture = Registered::new(CAPTURE_ID, VK_L, "L")?;
    let paste = Registered::new(PASTE_ID, VK_V, "V")?;
    Ok([capture, paste])
}

fn hotkey_action(id: WPARAM, keys: LPARAM) -> Option<&'static str> {
    let mods = keys as u32 & 0xffff;
    if mods & !MOD_NOREPEAT != MODS {
        return None;
    }
    match (id as i32, (keys as u32 >> 16) as u16) {
        (CAPTURE_ID, VK_L) => Some("capture"),
        (PASTE_ID, VK_V) => Some("paste"),
        _ => None,
    }
}

struct HotkeyThread {
    id: u32,
    stopping: Arc<AtomicBool>,
    join: thread::JoinHandle<()>,
}

static HOTKEYS: Mutex<Option<HotkeyThread>> = Mutex::new(None);

/// Idempotent. The callback runs on the hotkey queue; only enqueue work here.
/// Registration is all-or-nothing and is acknowledged before returning success.
pub fn start_hotkeys(f: impl Fn(&str) + Send + 'static) -> Result<(), String> {
    let mut slot = HOTKEYS.lock().map_err(|_| "快捷键状态异常")?;
    if slot.as_ref().is_some_and(|h| !h.join.is_finished()) {
        return Ok(());
    }
    let (ready, rx) = mpsc::sync_channel(1);
    let stopping = Arc::new(AtomicBool::new(false));
    let stop = Arc::clone(&stopping);
    let join = thread::Builder::new()
        .name("lingocr-hotkeys".into())
        .spawn(move || unsafe {
            let mut msg = MSG::default();
            // Force creation of the thread queue before advertising its thread ID.
            PeekMessageW(&mut msg, null_mut(), 0, 0, PM_NOREMOVE);
            let _registrations = match register_keys() {
                Ok(keys) => keys,
                Err(e) => {
                    let _ = ready.send(Err(e));
                    return;
                }
            };
            if ready.send(Ok(GetCurrentThreadId())).is_err() {
                return;
            }
            while !stop.load(Ordering::Acquire) && GetMessageW(&mut msg, null_mut(), 0, 0) > 0 {
                if msg.message == WM_HOTKEY && msg.hwnd.is_null() && !stop.load(Ordering::Acquire) {
                    if let Some(action) = hotkey_action(msg.wParam, msg.lParam) {
                        f(action);
                    }
                }
            }
        })
        .map_err(|e| format!("启动快捷键线程失败：{e}"))?;
    let id = rx.recv().map_err(|_| "快捷键线程启动异常")??;
    *slot = Some(HotkeyThread { id, stopping, join });
    Ok(())
}

/// Disable callbacks, wake the message loop and wait for both unregisters.
pub fn stop_hotkeys() -> Result<(), String> {
    let mut slot = HOTKEYS.lock().map_err(|_| "快捷键状态异常")?;
    let Some(worker) = slot.take() else {
        return Ok(());
    };
    worker.stopping.store(true, Ordering::Release);
    if !worker.join.is_finished()
        && unsafe { PostThreadMessageW(worker.id, WM_NULL, 0, 0) } == 0
        && !worker.join.is_finished()
    {
        let error = last_error("无法停止快捷键线程");
        worker.stopping.store(false, Ordering::Release);
        *slot = Some(worker);
        return Err(error);
    }
    drop(slot);
    if worker.join.thread().id() != thread::current().id() {
        worker.join.join().map_err(|_| "快捷键线程意外退出")?;
    }
    Ok(())
}
