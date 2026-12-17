//! Cached Windows UI Automation traversal (`IUIAutomationCacheRequest`) and silent Pattern motor.

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Copy, Default)]
pub struct ControlTarget<'a> {
    pub window_title: &'a str,
    pub process_name: &'a str,
    pub control_name: &'a str,
    pub automation_id: &'a str,
    pub control_type: &'a str,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiaElement {
    pub id: usize,
    pub name: String,
    pub control_type: String,
    pub automation_id: String,
    pub class_name: String,
    pub cx: i32,
    pub cy: i32,
    pub editable: bool,
    pub supports_silent: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UiaActionResult {
    pub name: String,
    pub control_type: String,
    pub automation_id: String,
    pub cx: i32,
    pub cy: i32,
    pub silent: bool,
}

pub fn control_type_name(id: i32) -> &'static str {
    match id {
        50000 => "ButtonControl",
        50001 => "CalendarControl",
        50002 => "CheckBoxControl",
        50003 => "ComboBoxControl",
        50004 => "EditControl",
        50005 => "HyperlinkControl",
        50006 => "ImageControl",
        50007 => "ListItemControl",
        50008 => "ListControl",
        50009 => "MenuControl",
        50010 => "MenuBarControl",
        50011 => "MenuItemControl",
        50012 => "ProgressBarControl",
        50013 => "RadioButtonControl",
        50014 => "ScrollBarControl",
        50015 => "SliderControl",
        50016 => "SpinnerControl",
        50017 => "StatusBarControl",
        50018 => "TabControl",
        50019 => "TabItemControl",
        50020 => "TextControl",
        50021 => "ToolBarControl",
        50022 => "ToolTipControl",
        50023 => "TreeControl",
        50024 => "TreeItemControl",
        50025 => "CustomControl",
        50026 => "GroupControl",
        50027 => "ThumbControl",
        50028 => "DataGridControl",
        50029 => "DataItemControl",
        50030 => "DocumentControl",
        50031 => "SplitButtonControl",
        50032 => "WindowControl",
        50033 => "PaneControl",
        50034 => "HeaderControl",
        50035 => "HeaderItemControl",
        50036 => "TableControl",
        50037 => "TitleBarControl",
        50038 => "SeparatorControl",
        _ => "Control",
    }
}

pub fn is_interactive_control_type(name: &str) -> bool {
    matches!(
        name,
        "ButtonControl"
            | "CheckBoxControl"
            | "ComboBoxControl"
            | "EditControl"
            | "HyperlinkControl"
            | "ListItemControl"
            | "MenuItemControl"
            | "RadioButtonControl"
            | "SplitButtonControl"
            | "TabItemControl"
            | "TreeItemControl"
            | "DocumentControl"
    )
}

#[cfg(windows)]
mod imp {
    use super::*;
    use crate::window::{activate_hwnd, find_window};
    use crate::{ComScope, NativeError, Result};
    use std::collections::{HashSet, VecDeque};
    use windows::core::BSTR;
    use windows::Win32::Foundation::HWND;
    use windows::Win32::System::Com::{CoCreateInstance, CLSCTX_INPROC_SERVER};
    use windows::Win32::UI::Accessibility::{
        CUIAutomation, IUIAutomation, IUIAutomationCacheRequest, IUIAutomationElement,
        IUIAutomationInvokePattern, IUIAutomationSelectionItemPattern, IUIAutomationTogglePattern,
        IUIAutomationValuePattern, TreeScope_Element, UIA_AutomationIdPropertyId,
        UIA_BoundingRectanglePropertyId, UIA_ClassNamePropertyId, UIA_ControlTypePropertyId,
        UIA_InvokePatternId, UIA_IsEnabledPropertyId, UIA_IsInvokePatternAvailablePropertyId,
        UIA_IsOffscreenPropertyId, UIA_IsSelectionItemPatternAvailablePropertyId,
        UIA_IsTogglePatternAvailablePropertyId, UIA_IsValuePatternAvailablePropertyId,
        UIA_NamePropertyId, UIA_SelectionItemPatternId, UIA_TogglePatternId, UIA_ValuePatternId,
    };
    use windows::Win32::UI::Input::KeyboardAndMouse::{
        SendInput, INPUT, INPUT_0, INPUT_KEYBOARD, INPUT_MOUSE, KEYBDINPUT, KEYEVENTF_KEYUP,
        MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_MOVE,
        MOUSEEVENTF_VIRTUALDESK, MOUSEINPUT, VK_RETURN,
    };
    use windows::Win32::UI::WindowsAndMessaging::{
        GetSystemMetrics, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN, SM_XVIRTUALSCREEN,
        SM_YVIRTUALSCREEN,
    };

    fn create_automation_and_cache() -> Result<(IUIAutomation, IUIAutomationCacheRequest)> {
        // SAFETY: `CUIAutomation` is a standard Windows COM class supporting `IUIAutomation`.
        let uia: IUIAutomation =
            unsafe { CoCreateInstance(&CUIAutomation, None, CLSCTX_INPROC_SERVER) }.map_err(
                |e| NativeError::Win32(format!("CoCreateInstance(CUIAutomation) failed: {e}")),
            )?;
        let req = unsafe { uia.CreateCacheRequest() }
            .map_err(|e| NativeError::Win32(format!("CreateCacheRequest failed: {e}")))?;
        unsafe {
            let _ = req.SetTreeScope(TreeScope_Element);
            for prop in [
                UIA_NamePropertyId,
                UIA_ControlTypePropertyId,
                UIA_AutomationIdPropertyId,
                UIA_ClassNamePropertyId,
                UIA_BoundingRectanglePropertyId,
                UIA_IsEnabledPropertyId,
                UIA_IsOffscreenPropertyId,
                UIA_IsInvokePatternAvailablePropertyId,
                UIA_IsTogglePatternAvailablePropertyId,
                UIA_IsSelectionItemPatternAvailablePropertyId,
                UIA_IsValuePatternAvailablePropertyId,
            ] {
                let _ = req.AddProperty(prop);
            }
        }
        Ok((uia, req))
    }

    fn cached_bool_prop(
        el: &IUIAutomationElement,
        prop_id: windows::Win32::UI::Accessibility::UIA_PROPERTY_ID,
    ) -> bool {
        // SAFETY: Reading cached VARIANT property from `IUIAutomationElement`.
        let Ok(val) = (unsafe { el.GetCachedPropertyValue(prop_id) }) else {
            return false;
        };
        bool::try_from(&val).unwrap_or(false)
    }

    fn collect_cached(
        hwnd_val: isize,
        max_depth: usize,
        max_nodes: usize,
    ) -> Result<Vec<(IUIAutomationElement, UiaElement)>> {
        let _com = ComScope::init()?;
        let (uia, req) = create_automation_and_cache()?;
        let walker = unsafe { uia.ControlViewWalker() }
            .map_err(|e| NativeError::Win32(format!("ControlViewWalker failed: {e}")))?;
        let root = unsafe { uia.ElementFromHandleBuildCache(HWND(hwnd_val as *mut _), &req) }
            .map_err(|e| {
                NativeError::NotFound(format!("ElementFromHandleBuildCache failed: {e}"))
            })?;

        let mut out = Vec::new();
        let mut queue = VecDeque::new();
        queue.push_back((root, 0usize));
        let mut visited = 0usize;
        let mut seen = HashSet::new();

        while let Some((curr, depth)) = queue.pop_front() {
            visited += 1;
            if visited > max_nodes {
                break;
            }
            if let Ok(rect) = unsafe { curr.CachedBoundingRectangle() } {
                let w = rect.right - rect.left;
                let h = rect.bottom - rect.top;
                let enabled = unsafe { curr.CachedIsEnabled() }
                    .map(|b| b.as_bool())
                    .unwrap_or(true);
                let offscreen = unsafe { curr.CachedIsOffscreen() }
                    .map(|b| b.as_bool())
                    .unwrap_or(false);
                if enabled && !offscreen && (10..=1800).contains(&w) && (10..=1000).contains(&h) {
                    let name = unsafe { curr.CachedName() }
                        .map(|s| s.to_string())
                        .unwrap_or_default();
                    let aid = unsafe { curr.CachedAutomationId() }
                        .map(|s| s.to_string())
                        .unwrap_or_default();
                    let cls = unsafe { curr.CachedClassName() }
                        .map(|s| s.to_string())
                        .unwrap_or_default();
                    let ctype_id = unsafe { curr.CachedControlType() }
                        .map(|c| c.0)
                        .unwrap_or(0);
                    let ctype = control_type_name(ctype_id).to_string();

                    if is_interactive_control_type(&ctype)
                        || (!name.trim().is_empty() && !aid.trim().is_empty())
                    {
                        let cx = rect.left + w / 2;
                        let cy = rect.top + h / 2;
                        let dedup = (cx / 4, cy / 4, ctype.clone());
                        if seen.insert(dedup) {
                            let silent_ok =
                                cached_bool_prop(&curr, UIA_IsInvokePatternAvailablePropertyId)
                                    || cached_bool_prop(
                                        &curr,
                                        UIA_IsTogglePatternAvailablePropertyId,
                                    )
                                    || cached_bool_prop(
                                        &curr,
                                        UIA_IsSelectionItemPatternAvailablePropertyId,
                                    )
                                    || cached_bool_prop(
                                        &curr,
                                        UIA_IsValuePatternAvailablePropertyId,
                                    );
                            let id = out.len() + 1;
                            let info = UiaElement {
                                id,
                                name: name.trim().chars().take(60).collect(),
                                control_type: ctype.clone(),
                                automation_id: aid.trim().chars().take(60).collect(),
                                class_name: cls.trim().chars().take(40).collect(),
                                cx,
                                cy,
                                editable: matches!(
                                    ctype.as_str(),
                                    "EditControl" | "DocumentControl" | "ComboBoxControl"
                                ),
                                supports_silent: silent_ok,
                            };
                            out.push((curr.clone(), info));
                        }
                    }
                }
            }

            if depth < max_depth {
                if let Ok(mut child) = unsafe { walker.GetFirstChildElementBuildCache(&curr, &req) }
                {
                    loop {
                        queue.push_back((child.clone(), depth + 1));
                        match unsafe { walker.GetNextSiblingElementBuildCache(&child, &req) } {
                            Ok(next) => child = next,
                            Err(_) => break,
                        }
                    }
                }
            }
        }
        Ok(out)
    }

    pub fn snapshot_actionable_controls(
        hwnd_val: isize,
        max_depth: usize,
        max_nodes: usize,
        max_elements: usize,
    ) -> Result<Vec<UiaElement>> {
        let items = collect_cached(hwnd_val, max_depth, max_nodes)?;
        Ok(items
            .into_iter()
            .take(max_elements)
            .map(|(_, info)| info)
            .collect())
    }

    fn send_left_click_xy(x: i32, y: i32) -> Result<()> {
        // SAFETY: Reading virtual screen metrics and sending hardware mouse click via `SendInput`.
        unsafe {
            let vx = GetSystemMetrics(SM_XVIRTUALSCREEN);
            let vy = GetSystemMetrics(SM_YVIRTUALSCREEN);
            let vw = GetSystemMetrics(SM_CXVIRTUALSCREEN).max(1);
            let vh = GetSystemMetrics(SM_CYVIRTUALSCREEN).max(1);
            let norm_x = ((x - vx) as i64 * 65535 / (vw - 1).max(1) as i64) as i32;
            let norm_y = ((y - vy) as i64 * 65535 / (vh - 1).max(1) as i64) as i32;
            let mk = |flags| INPUT {
                r#type: INPUT_MOUSE,
                Anonymous: INPUT_0 {
                    mi: MOUSEINPUT {
                        dx: norm_x,
                        dy: norm_y,
                        mouseData: 0,
                        dwFlags: flags,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            };
            let seq = [
                mk(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK),
                mk(MOUSEEVENTF_LEFTDOWN),
                mk(MOUSEEVENTF_LEFTUP),
            ];
            let sent = SendInput(&seq, std::mem::size_of::<INPUT>() as i32);
            if sent != seq.len() as u32 {
                return Err(NativeError::Win32(
                    "SendInput mouse click incomplete".into(),
                ));
            }
        }
        Ok(())
    }

    fn matches_target(
        info: &UiaElement,
        control_name: &str,
        automation_id: &str,
        control_type: &str,
    ) -> bool {
        if !automation_id.is_empty() && info.automation_id != automation_id {
            return false;
        }
        if !control_type.is_empty() && !info.control_type.eq_ignore_ascii_case(control_type) {
            return false;
        }
        if !control_name.is_empty()
            && !info
                .name
                .to_lowercase()
                .contains(&control_name.to_lowercase())
        {
            return false;
        }
        true
    }

    fn try_silent_pattern_click(el: &IUIAutomationElement) -> bool {
        // SAFETY: Querying standard UIA invocation/toggle/selection patterns on a live cached element.
        unsafe {
            if let Ok(inv) =
                el.GetCurrentPatternAs::<IUIAutomationInvokePattern>(UIA_InvokePatternId)
            {
                if inv.Invoke().is_ok() {
                    return true;
                }
            }
            if let Ok(tog) =
                el.GetCurrentPatternAs::<IUIAutomationTogglePattern>(UIA_TogglePatternId)
            {
                if tog.Toggle().is_ok() {
                    return true;
                }
            }
            if let Ok(sel) = el.GetCurrentPatternAs::<IUIAutomationSelectionItemPattern>(
                UIA_SelectionItemPatternId,
            ) {
                if sel.Select().is_ok() {
                    return true;
                }
            }
        }
        false
    }

    pub fn click_control(
        target: ControlTarget<'_>,
        silent: bool,
        use_invoke: bool,
    ) -> Result<UiaActionResult> {
        let win = find_window(target.window_title, target.process_name, None, false).ok_or_else(
            || NativeError::NotFound(format!("Window not found: '{}'", target.window_title)),
        )?;
        if !silent {
            let _ = activate_hwnd(win.hwnd);
        }
        let controls = collect_cached(win.hwnd, 7, 360)?;
        let (el, info) = controls
            .into_iter()
            .find(|(_, info)| {
                matches_target(
                    info,
                    target.control_name,
                    target.automation_id,
                    target.control_type,
                )
            })
            .ok_or_else(|| {
                NativeError::NotFound(format!(
                    "UIA control not found (name='{}', id='{}', type='{}')",
                    target.control_name, target.automation_id, target.control_type
                ))
            })?;

        if (silent || use_invoke) && try_silent_pattern_click(&el) {
            return Ok(UiaActionResult {
                name: info.name,
                control_type: info.control_type,
                automation_id: info.automation_id,
                cx: info.cx,
                cy: info.cy,
                silent: true,
            });
        }
        if silent {
            return Err(NativeError::SilentUnsupported(
                "Target control does not support Invoke/Toggle/SelectionItem Pattern".into(),
            ));
        }
        send_left_click_xy(info.cx, info.cy)?;
        Ok(UiaActionResult {
            name: info.name,
            control_type: info.control_type,
            automation_id: info.automation_id,
            cx: info.cx,
            cy: info.cy,
            silent: false,
        })
    }

    pub fn send_enter_key() -> Result<()> {
        // SAFETY: Sending virtual key down/up for VK_RETURN via Win32 `SendInput`.
        unsafe {
            let mk = |flags| INPUT {
                r#type: INPUT_KEYBOARD,
                Anonymous: INPUT_0 {
                    ki: KEYBDINPUT {
                        wVk: VK_RETURN,
                        wScan: 0,
                        dwFlags: flags,
                        time: 0,
                        dwExtraInfo: 0,
                    },
                },
            };
            let seq = [mk(Default::default()), mk(KEYEVENTF_KEYUP)];
            let sent = SendInput(&seq, std::mem::size_of::<INPUT>() as i32);
            if sent != seq.len() as u32 {
                return Err(NativeError::Win32("SendInput Enter failed".into()));
            }
        }
        Ok(())
    }

    pub fn set_control_text(
        text: &str,
        target: ControlTarget<'_>,
        silent: bool,
        press_enter: bool,
    ) -> Result<UiaActionResult> {
        if silent && press_enter {
            return Err(NativeError::SilentUnsupported(
                "Background silent input cannot also press Enter".into(),
            ));
        }
        let win = find_window(target.window_title, target.process_name, None, false).ok_or_else(
            || NativeError::NotFound(format!("Window not found: '{}'", target.window_title)),
        )?;
        if !silent {
            let _ = activate_hwnd(win.hwnd);
        }
        let controls = collect_cached(win.hwnd, 7, 360)?;
        let (el, info) = controls
            .into_iter()
            .find(|(_, info)| {
                matches_target(
                    info,
                    target.control_name,
                    target.automation_id,
                    target.control_type,
                )
            })
            .ok_or_else(|| {
                NativeError::NotFound(format!(
                    "UIA input control not found (name='{}', id='{}')",
                    target.control_name, target.automation_id
                ))
            })?;

        // SAFETY: Querying `IUIAutomationValuePattern` and setting BSTR value on non-readonly control.
        let set_ok = unsafe {
            if let Ok(vp) = el.GetCurrentPatternAs::<IUIAutomationValuePattern>(UIA_ValuePatternId)
            {
                let readonly = vp.CurrentIsReadOnly().map(|b| b.as_bool()).unwrap_or(true);
                if !readonly {
                    if !silent {
                        let _ = el.SetFocus();
                    }
                    vp.SetValue(&BSTR::from(text)).is_ok()
                } else {
                    false
                }
            } else {
                false
            }
        };
        if !set_ok {
            return Err(NativeError::SilentUnsupported(
                "Target control lacks writable ValuePattern".into(),
            ));
        }
        if press_enter && !silent {
            send_enter_key()?;
        }
        Ok(UiaActionResult {
            name: info.name,
            control_type: info.control_type,
            automation_id: info.automation_id,
            cx: info.cx,
            cy: info.cy,
            silent,
        })
    }
}

#[cfg(not(windows))]
mod imp {
    use super::*;
    use crate::{NativeError, Result};

    pub fn snapshot_actionable_controls(
        _hwnd_val: isize,
        _max_depth: usize,
        _max_nodes: usize,
        _max_elements: usize,
    ) -> Result<Vec<UiaElement>> {
        Ok(Vec::new())
    }

    pub fn click_control(
        _target: ControlTarget<'_>,
        _silent: bool,
        _use_invoke: bool,
    ) -> Result<UiaActionResult> {
        Err(NativeError::Win32("Not running on Windows".into()))
    }

    pub fn set_control_text(
        _text: &str,
        _target: ControlTarget<'_>,
        _silent: bool,
        _press_enter: bool,
    ) -> Result<UiaActionResult> {
        Err(NativeError::Win32("Not running on Windows".into()))
    }
}

pub use imp::{click_control, set_control_text, snapshot_actionable_controls};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_standard_uia_control_types() {
        assert_eq!(control_type_name(50000), "ButtonControl");
        assert_eq!(control_type_name(50004), "EditControl");
        assert!(is_interactive_control_type("ButtonControl"));
        assert!(!is_interactive_control_type("TextControl"));
    }
}
