"""UI Automation (Jai Surya): find the buttons, boxes and links of the window in front by the names
screen readers hear, and press them.

Icons have no words on screen (YouTube's like button is a thumb and a number), so OCR can't find
them, but browsers and most apps give every control a name ("like this video along with 1,234 other
people", "Subscribe to X.", "Type a message"). Windows UI Automation reads those names, whether the
control is on screen or not, and can press, toggle, focus or scroll to it.

Chrome and Edge only build the page's part of the tree after an accessibility client asks once, so
LIST asks a second time when it finds no page in a browser window.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from app.tools._shell import NOT_WINDOWS, is_windows, powershell

MAX_ELEMENTS = 2500  # a long feed can have thousands; enough for what's near the top
MAX_NAME = 200

_HEAD = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
Add-Type -Namespace J -Name U -MemberDefinition (
  '[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();')
$A = [System.Windows.Automation.AutomationElement]
$hwnd = [J.U]::GetForegroundWindow()
if ($env:ARG_HWND) { $hwnd = [IntPtr][int64]$env:ARG_HWND }
if ($hwnd -eq [IntPtr]::Zero) { 'NO_WINDOW'; exit }
try { $root = $A::FromHandle($hwnd) } catch { 'NO_WINDOW'; exit }
"""

# One line per named control: runtime id, type, name, x, y, w, h, offscreen, toggle state.
LIST = _HEAD + r"""
$CT = [System.Windows.Automation.ControlType]
$want = @($CT::Button, $CT::Hyperlink, $CT::Edit, $CT::Text, $CT::CheckBox, $CT::MenuItem, $CT::ListItem,
  $CT::TabItem, $CT::Document, $CT::RadioButton, $CT::ComboBox, $CT::SplitButton)
$or = New-Object System.Windows.Automation.OrCondition(@($want | ForEach-Object {
  New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty, $_) }))
$max = [int]$env:ARG_MAX
$cache = New-Object System.Windows.Automation.CacheRequest  # fetch everything in one go: much faster
$cache.AutomationElementMode = [System.Windows.Automation.AutomationElementMode]::None
foreach ($p in @($A::NameProperty, $A::ControlTypeProperty, $A::BoundingRectangleProperty, $A::IsOffscreenProperty,
  $A::RuntimeIdProperty, [System.Windows.Automation.TogglePattern]::ToggleStateProperty,
  $A::IsTogglePatternAvailableProperty)) { $cache.Add($p) }
$all = @()
for ($try = 0; $try -lt 4; $try++) {
  $cache.Push()
  try { $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $or) } finally { $cache.Pop() }
  $page = @($all | Where-Object { $_.Cached.ControlType -eq $CT::Document }).Count
  if ($page -gt 0 -or $root.Current.ClassName -notlike 'Chrome_WidgetWin*') { break }
  Start-Sleep -Milliseconds 700  # Chrome / Edge / WhatsApp Web: the page appears after the first ask
}
'WINDOW' + "`t" + $root.Current.Name
$n = 0
foreach ($e in $all) {
  if ($n -ge $max) { break }
  try {
    $c = $e.Cached
    $name = ($c.Name -replace '\s+', ' ').Trim()
    if (-not $name) { continue }
    $r = $c.BoundingRectangle
    if ($r.IsEmpty) { $r = New-Object System.Windows.Rect(0, 0, 0, 0) }
    $toggle = ''
    if ($e.GetCachedPropertyValue($A::IsTogglePatternAvailableProperty)) {
      $toggle = [string]$e.GetCachedPropertyValue([System.Windows.Automation.TogglePattern]::ToggleStateProperty) }
    $id = ($e.GetCachedPropertyValue($A::RuntimeIdProperty) -join '.')
    $type = $c.ControlType.ProgrammaticName -replace 'ControlType.', ''
    $name = $name.Substring(0, [Math]::Min($name.Length, 200))
    "{0}`t{1}`t{2}`t{3}`t{4}`t{5}`t{6}`t{7}`t{8}`t" -f $id, $type, $name, [int]$r.X, [int]$r.Y,
      [int]$r.Width, [int]$r.Height, $c.IsOffscreen, $toggle
    $n++
  } catch { }
}
"""

# The text of the web page in the browser (the one in front, else any open one), as screen readers read it:
# works in every language, unlike OCR. Up to ARG_MAX characters.
PAGE_TEXT = _HEAD.replace("if ($hwnd -eq [IntPtr]::Zero) { 'NO_WINDOW'; exit }", "") + r"""
$isBrowser = $false
try { $cls = $root.Current.ClassName; $isBrowser = $cls -like 'Chrome_WidgetWin*' -or $cls -eq 'MozillaWindowClass' }
catch { }
if (-not $isBrowser) {
  $p = Get-Process brave, chrome, msedge, firefox -ErrorAction SilentlyContinue |
       Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
  if (-not $p) { 'NO_BROWSER'; exit }
  $root = $A::FromHandle($p.MainWindowHandle)
}
$doc = $null
$cond = New-Object System.Windows.Automation.PropertyCondition($A::ControlTypeProperty,
  [System.Windows.Automation.ControlType]::Document)
for ($try = 0; $try -lt 4 -and -not $doc; $try++) {
  $doc = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
  if (-not $doc) { Start-Sleep -Milliseconds 700 }  # Chromium builds the page's tree after the first ask
}
if (-not $doc) { 'NO_PAGE'; exit }
'TITLE' + "`t" + $root.Current.Name
$tp = $null
if ($doc.TryGetCurrentPattern([System.Windows.Automation.TextPattern]::Pattern, [ref]$tp)) {
  $tp.DocumentRange.GetText([int]$env:ARG_MAX)
} else { 'NO_TEXT' }
"""

# Act on one control, found again by its runtime id. ARG_DO: press, focus or scroll.
ACT = _HEAD + r"""
$ids = [int[]]($env:ARG_ID -split '\.')
$cond = New-Object System.Windows.Automation.PropertyCondition($A::RuntimeIdProperty, $ids)
$e = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
if (-not $e) { 'GONE'; exit }
function Pat($p) { $o = $null; if ($e.TryGetCurrentPattern($p, [ref]$o)) { return $o } ; return $null }
$s = Pat ([System.Windows.Automation.ScrollItemPattern]::Pattern)
if ($s -and $e.Current.IsOffscreen) { try { $s.ScrollIntoView(); Start-Sleep -Milliseconds 300 } catch { } }
$did = 'none'
if ($env:ARG_DO -eq 'press') {
  $i = Pat ([System.Windows.Automation.InvokePattern]::Pattern)
  $t = Pat ([System.Windows.Automation.TogglePattern]::Pattern)
  $sel = Pat ([System.Windows.Automation.SelectionItemPattern]::Pattern)
  $x = Pat ([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
  $now = ''; if ($t) { $now = [string]$t.Current.ToggleState }
  if ($env:ARG_UNLESS -and $now -eq $env:ARG_UNLESS) { $did = 'already' }  # liked meanwhile: don't un-like
  elseif ($i) { $i.Invoke(); $did = 'invoke' }
  elseif ($t) { $t.Toggle(); $did = 'toggle' }
  elseif ($sel) { $sel.Select(); $did = 'select' }
  elseif ($x) { $x.Expand(); $did = 'expand' }
} elseif ($env:ARG_DO -eq 'focus') {
  try { $e.SetFocus(); $did = 'focus' } catch { }
} elseif ($env:ARG_DO -eq 'scroll') {
  if ($s) { $did = 'scroll' }
}
Start-Sleep -Milliseconds 400
$c = $e.Current
$t = Pat ([System.Windows.Automation.TogglePattern]::Pattern)
$state = ''; if ($t) { $state = [string]$t.Current.ToggleState }
$r = $c.BoundingRectangle
"{0}`t{1}`t{2}`t{3}`t{4}`t{5}`t{6}`t{7}" -f $did, (($c.Name -replace '\s+', ' ').Trim()), $state, [int]$r.X, [int]$r.Y,
  [int]$r.Width, [int]$r.Height, $c.IsOffscreen
"""


@dataclass
class Element:
    id: str
    type: str  # Button, Hyperlink, Edit, Text, CheckBox, MenuItem, ListItem, ...
    name: str
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    offscreen: bool = False
    toggle: bool | None = None  # True = pressed / on (liked, subscribed), None = not a toggle

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    @property
    def on_screen(self) -> bool:
        return not self.offscreen and self.w > 0 and self.h > 0


def _toggle(text: str) -> bool | None:
    return {"On": True, "Off": False}.get(text.strip())


def parse_list(stdout: str) -> tuple[str, list[Element]]:
    """LIST's output -> (window title, elements)."""
    title, found = "", []
    for line in stdout.splitlines():
        cols = line.rstrip("\r").split("\t")
        if cols[0] == "WINDOW":
            title = cols[1] if len(cols) > 1 else ""
            continue
        if len(cols) < 10:
            continue
        try:
            x, y, w, h = (int(c) for c in cols[3:7])
        except ValueError:
            continue
        found.append(Element(cols[0], cols[1], cols[2][:MAX_NAME], x, y, w, h, cols[7] == "True",
                             _toggle(cols[8])))
    return title, found


async def window_elements(hwnd: int | None = None) -> tuple[str, list[Element]] | dict:
    """The named controls of the window in front (or of hwnd): (window title, elements), or an error."""
    if not is_windows():
        return NOT_WINDOWS
    args = {"max": str(MAX_ELEMENTS)}
    if hwnd:
        args["hwnd"] = str(hwnd)
    try:
        out = await powershell(LIST, timeout=30, **args)
    except TimeoutError:
        return {"error": "The window took too long to answer."}
    if out.stdout.strip() == "NO_WINDOW":
        return {"error": "There's no window in front."}
    if out.returncode != 0 and not out.stdout.strip():
        return {"error": (out.stderr or "Reading the window failed").strip()[:200]}
    return parse_list(out.stdout)


@dataclass
class Result:
    did: str  # invoke / toggle / select / expand / focus / scroll / none / gone
    name: str = ""
    toggle: bool | None = None
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    offscreen: bool = False


def parse_act(stdout: str) -> Result:
    line = stdout.strip().splitlines()[-1] if stdout.strip() else ""
    if line in ("", "GONE", "NO_WINDOW"):
        return Result("gone")
    cols = line.split("\t")
    if len(cols) < 8:
        return Result("gone")
    try:
        x, y, w, h = (int(c) for c in cols[3:7])
    except ValueError:
        x = y = w = h = 0
    return Result(cols[0], cols[1], _toggle(cols[2]), x, y, w, h, cols[7] == "True")


async def page_text(limit: int = 60000) -> dict:
    """{"title", "text"} of the page in the browser (in front, else any open one), or {"error"}."""
    if not is_windows():
        return NOT_WINDOWS
    out = await powershell(PAGE_TEXT, timeout=40, max=str(limit))
    lines = out.stdout.splitlines()
    first = lines[0].strip() if lines else ""
    if first in ("NO_BROWSER", "NO_PAGE", "NO_TEXT", "") or out.returncode != 0:
        why = {"NO_BROWSER": "No browser is open.", "NO_PAGE": "I can't find a web page in the browser.",
               "NO_TEXT": "The browser didn't share the page's text."}
        return {"error": why.get(first, "I couldn't read the page.")}
    title = first.split("\t", 1)[1] if first.startswith("TITLE\t") else ""
    return {"title": title, "text": "\n".join(line for line in lines[1:] if line.strip())}


async def act(element: Element, do: str = "press", hwnd: int | None = None, unless: str = "") -> Result:
    """press (invoke / toggle / select / expand), focus or scroll to the element, scrolling it into
    view first if it's off screen. A control with none of those (a plain text box on a web page)
    comes back with did='none' and its place on screen, to click. unless='On' / 'Off': don't press a
    toggle that is already in that state (did='already'), checked right before pressing."""
    args = {"id": element.id, "do": do, "unless": unless}
    if hwnd:
        args["hwnd"] = str(hwnd)
    try:
        out = await powershell(ACT, timeout=20, **args)
    except TimeoutError:
        return Result("gone")
    return parse_act(out.stdout)


async def click(element: Element | Result) -> None:
    """A real mouse click in the middle of the element (for controls that only react to the mouse)."""
    from app.tools.screen import _click

    await asyncio.to_thread(_click, element.x + element.w // 2, element.y + element.h // 2)


async def press(element: Element, hwnd: int | None = None, unless: str = "") -> Result:
    """Press it the way a screen reader would, or click it when it has no way to be pressed."""
    result = await act(element, "press", hwnd, unless)
    if result.did == "none" and result.w and not result.offscreen:
        await click(result)
        await asyncio.sleep(0.4)
        result.did = "click"
    return result
