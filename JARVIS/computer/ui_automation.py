"""Windows 11 UI Automation inspection, element clicking, and precision mouse input."""
from __future__ import annotations

import json
import subprocess
import sys
from typing import Any


def _run_ps_json(ps_script: str, timeout: int = 18) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"verified": False, "error": "Windows UI Automation requires Windows 11."}
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = proc.stdout.strip()
        if proc.returncode != 0:
            return {
                "verified": False,
                "error": proc.stderr.strip()[:400] or out or "UI Automation command failed.",
            }
        if not out:
            return {"verified": False, "error": "UI Automation returned empty output."}
        return json.loads(out)
    except Exception as exc:
        return {"verified": False, "error": str(exc)}


def _click_at_xy(x: int, y: int, button: str = "left", double: bool = False) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"verified": False, "error": "Mouse input requires Windows 11."}
    try:
        import ctypes

        user32 = ctypes.windll.user32
        user32.SetCursorPos(int(x), int(y))

        btn = button.strip().lower()
        if btn == "right":
            down_flag, up_flag = 0x0008, 0x0010
        elif btn == "middle":
            down_flag, up_flag = 0x0020, 0x0040
        else:
            down_flag, up_flag = 0x0002, 0x0004

        repeats = 2 if double else 1
        for _ in range(repeats):
            user32.mouse_event(down_flag, 0, 0, 0, 0)
            user32.mouse_event(up_flag, 0, 0, 0, 0)
        return {"verified": True, "x": int(x), "y": int(y), "button": btn, "double": double}
    except Exception as exc:
        return {"verified": False, "error": str(exc)}


def mouse_action(
    action: str = "click",
    x: int | None = None,
    y: int | None = None,
    button: str = "left",
    delta: int = 0,
) -> dict[str, Any]:
    if sys.platform != "win32":
        return {"verified": False, "error": "Mouse automation requires Windows 11."}

    act = action.strip().lower()
    try:
        import ctypes

        user32 = ctypes.windll.user32
        if act == "move":
            if x is None or y is None:
                return {"verified": False, "error": "Move requires x and y coordinates."}
            user32.SetCursorPos(int(x), int(y))
            return {"verified": True, "action": "move", "x": int(x), "y": int(y)}

        if act == "scroll":
            if x is not None and y is not None:
                user32.SetCursorPos(int(x), int(y))
            wheel_units = int(delta or -3) * 120
            user32.mouse_event(0x0800, 0, 0, wheel_units, 0)
            return {"verified": True, "action": "scroll", "delta": int(delta or -3)}

        if x is None or y is None:
            class _POINT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

            pt = _POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            x, y = pt.x, pt.y

        if act in {"double_click", "double", "dblclick"}:
            return _click_at_xy(int(x), int(y), button=button, double=True)
        if act in {"right_click", "right"}:
            return _click_at_xy(int(x), int(y), button="right", double=False)
        if act == "click":
            return _click_at_xy(int(x), int(y), button=button, double=False)
        return {"verified": False, "error": f"Unknown mouse action '{action}'."}
    except Exception as exc:
        return {"verified": False, "error": str(exc)}


def list_ui_elements(window_title: str = "", limit: int = 40) -> dict[str, Any]:
    cap = max(5, min(100, int(limit)))
    safe_win = window_title.strip().replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$auto = [System.Windows.Automation.AutomationElement]
$root = $auto::RootElement
$target = $null
$winQuery = '{safe_win}'
if ($winQuery -ne '') {{
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($w in $wins) {{
        $n = $w.Current.Name
        if ($n -and $n.ToLower().Contains($winQuery.ToLower())) {{
            $target = $w
            break
        }}
    }}
}} else {{
    $focused = $auto::FocusedElement
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $cur = $focused
    while ($null -ne $cur) {{
        $parent = $walker.GetParent($cur)
        if ($null -eq $parent -or $parent -eq $root) {{
            $target = $cur
            break
        }}
        $cur = $parent
    }}
}}
if ($null -eq $target) {{ $target = $root }}
$allowed = @('Button','Edit','MenuItem','TabItem','CheckBox','RadioButton','ComboBox','Hyperlink','ListItem')
$items = New-Object System.Collections.ArrayList
$all = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
foreach ($el in $all) {{
    if ($items.Count -ge {cap}) {{ break }}
    $cur = $el.Current
    $ct = $cur.ControlType.ProgrammaticName -replace '^ControlType\\.',''
    if ($allowed -contains $ct) {{
        $name = ($cur.Name + '').Trim()
        if ($name -eq '' -and $ct -ne 'Edit') {{ continue }}
        $rect = $cur.BoundingRectangle
        if ([double]::IsInfinity($rect.Width) -or $rect.Width -le 0 -or $rect.Height -le 0) {{ continue }}
        $null = $items.Add([PSCustomObject]@{{
            name = $name
            control_type = $ct
            automation_id = ($cur.AutomationId + '')
            x = [int]($rect.X + $rect.Width / 2)
            y = [int]($rect.Y + $rect.Height / 2)
        }})
    }}
}}
[PSCustomObject]@{{
    verified = $true
    window = ($target.Current.Name + '')
    count = $items.Count
    elements = $items
}} | ConvertTo-Json -Depth 4 -Compress
""".strip()
    return _run_ps_json(ps_script)


def click_ui_element(
    name_query: str,
    window_title: str = "",
    control_type: str = "",
) -> dict[str, Any]:
    q = name_query.strip()
    if not q:
        return {"verified": False, "error": "Element name query cannot be empty."}
    if sys.platform != "win32":
        return {"verified": False, "error": "UI Automation clicking requires Windows 11."}

    safe_q = q.replace("'", "''")
    safe_win = window_title.strip().replace("'", "''")
    safe_ct = control_type.strip().replace("'", "''")

    ps_script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$auto = [System.Windows.Automation.AutomationElement]
$root = $auto::RootElement
$target = $null
$winQuery = '{safe_win}'
if ($winQuery -ne '') {{
    $wins = $root.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($w in $wins) {{
        $n = $w.Current.Name
        if ($n -and $n.ToLower().Contains($winQuery.ToLower())) {{
            $target = $w
            break
        }}
    }}
}} else {{
    $focused = $auto::FocusedElement
    $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
    $cur = $focused
    while ($null -ne $cur) {{
        $parent = $walker.GetParent($cur)
        if ($null -eq $parent -or $parent -eq $root) {{
            $target = $cur
            break
        }}
        $cur = $parent
    }}
}}
if ($null -eq $target) {{ $target = $root }}
$qLower = '{safe_q}'.ToLower()
$ctFilter = '{safe_ct}'.ToLower()
$match = $null
$all = $target.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
foreach ($el in $all) {{
    $cur = $el.Current
    $name = ($cur.Name + '').Trim()
    $aid = ($cur.AutomationId + '').Trim()
    $ct = ($cur.ControlType.ProgrammaticName -replace '^ControlType\\.','').ToLower()
    if ($ctFilter -ne '' -and $ct -ne $ctFilter) {{ continue }}
    if ($name.ToLower().Contains($qLower) -or ($aid -ne '' -and $aid.ToLower() -eq $qLower)) {{
        $match = $el
        break
    }}
}}
if ($null -eq $match) {{
    [PSCustomObject]@{{ verified = $false; error = "UI control matching '{safe_q}' not found." }} | ConvertTo-Json -Compress
    exit 0
}}
$invoked = $false
try {{
    $pat = $match.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
    $pat.Invoke()
    $invoked = $true
}} catch {{
    try {{
        $sel = $match.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
        $sel.Select()
        $invoked = $true
    }} catch {{}}
}}
$rect = $match.Current.BoundingRectangle
$cx = if ([double]::IsInfinity($rect.Width) -or $rect.Width -le 0) {{ -1 }} else {{ [int]($rect.X + $rect.Width / 2) }}
$cy = if ([double]::IsInfinity($rect.Height) -or $rect.Height -le 0) {{ -1 }} else {{ [int]($rect.Y + $rect.Height / 2) }}
[PSCustomObject]@{{
    verified = $true
    name = ($match.Current.Name + '')
    control_type = ($match.Current.ControlType.ProgrammaticName -replace '^ControlType\\.','')
    invoked = $invoked
    x = $cx
    y = $cy
}} | ConvertTo-Json -Compress
""".strip()

    res = _run_ps_json(ps_script)
    if not res.get("verified"):
        return res
    if res.get("invoked"):
        return res
    cx, cy = int(res.get("x", -1)), int(res.get("y", -1))
    if cx >= 0 and cy >= 0:
        clk = _click_at_xy(cx, cy, button="left", double=False)
        res["clicked_fallback"] = bool(clk.get("verified"))
        return res
    return {"verified": False, "error": f"Control '{res.get('name')}' found but has no clickable bounds."}
