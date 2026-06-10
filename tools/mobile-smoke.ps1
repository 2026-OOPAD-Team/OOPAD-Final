<#
.SYNOPSIS
    Mobile smoke test for the course-hub Django site, driven by the agent-browser CLI.

.DESCRIPTION
    Emulates an iPhone 14 viewport (390x844, DPR 1 so screenshots stay readable),
    logs in as a student, then visits a fixed list of student-facing pages.
    On each page it runs two JavaScript assertions and saves a screenshot:

      1. Overflow check : document.body.scrollWidth <= window.innerWidth
                          (both numbers are reported in the Notes column).
      2. Tab bar check  : #mobile-tabbar exists, its height is between 60 and 75 px,
                          its bottom edge equals window.innerHeight (+/- 2 px), and
                          every <a> inside it is fully inside the horizontal viewport.

    Each page is wrapped in try/catch so a single failure does not abort the run.
    A summary table (page, overflowOK, tabbarOK, notes) is printed at the end.
    Exit code is 1 if any check failed, 0 otherwise.

    Login note: agent-browser snapshot refs (@e1, @e2, ...) are assigned dynamically,
    which makes them unreliable for a non-interactive script. Instead, the login is
    done with "agent-browser eval": the script locates the username input by
    input[name="username"] (falling back to input[type=text]/input[type=email]) and
    the password input by input[name="password"] (falling back to
    input[type=password]), sets their values, and submits the surrounding form via
    form.submit(). Submitting the real form keeps Django's hidden CSRF input intact.

    Requirements: the "agent-browser" CLI must be on PATH
    (npm i -g agent-browser; agent-browser install). PowerShell 5.1 compatible.

.PARAMETER BaseUrl
    Base URL of the deployed site (no trailing slash needed).

.PARAMETER ScreenshotDir
    Directory where per-page screenshots are written. Created if missing.

.PARAMETER StudentUser
    Student account username used for login.

.PARAMETER StudentPass
    Student account password used for login.

.EXAMPLE
    # Run against the deployed instance with default demo credentials
    .\tools\mobile-smoke.ps1

.EXAMPLE
    # Run against a local dev server
    .\tools\mobile-smoke.ps1 -BaseUrl http://localhost:8000

.EXAMPLE
    # Custom credentials and screenshot directory
    .\tools\mobile-smoke.ps1 -StudentUser someuser -StudentPass somepass -ScreenshotDir C:\temp\smoke-shots
#>

param(
    [string]$BaseUrl = "https://ntnu-course-hub.aioproduction.com",
    [string]$ScreenshotDir = ".\smoke-screenshots",
    [string]$StudentUser = "41143203s",
    [string]$StudentPass = "demo1234"
)

$ErrorActionPreference = "Continue"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

function ConvertFrom-EvalOutput {
    # agent-browser eval prints the JS return value as raw text. The shape varies
    # (bare JSON, a JSON-encoded string containing JSON, or JSON surrounded by
    # extra CLI lines), so parse defensively and return $null when hopeless.
    param([object[]]$RawLines)

    if ($null -eq $RawLines) { return $null }
    $raw = (@($RawLines) | ForEach-Object { "$_" }) -join "`n"
    $raw = $raw.Trim()
    if ($raw.Length -eq 0) { return $null }

    $parsed = $null
    try { $parsed = $raw | ConvertFrom-Json } catch { $parsed = $null }

    # Double-encoded case: eval returned JSON.stringify(...), and the CLI printed
    # that string itself JSON-quoted. First parse yields a string; parse again.
    if ($parsed -is [string]) {
        try { $parsed = $parsed | ConvertFrom-Json } catch { }
    }
    if ($null -ne $parsed -and -not ($parsed -is [string])) { return $parsed }

    # Fallback: extract the outermost {...} block from noisy CLI output.
    $start = $raw.IndexOf('{')
    $end = $raw.LastIndexOf('}')
    if ($start -ge 0 -and $end -gt $start) {
        $candidate = $raw.Substring($start, $end - $start + 1)
        try { return ($candidate | ConvertFrom-Json) } catch { return $null }
    }
    return $null
}

function Invoke-BrowserEval {
    # Runs JS via "agent-browser eval -b <base64>". Base64 bypasses all shell
    # quoting problems (nested quotes, parentheses, etc.) in PowerShell 5.1.
    param([string]$Script)

    $b64 = [System.Convert]::ToBase64String([System.Text.Encoding]::UTF8.GetBytes($Script))
    $out = & agent-browser eval -b $b64
    return ConvertFrom-EvalOutput -RawLines $out
}

function ConvertTo-JsSingleQuoted {
    # Escapes a value so it is safe inside a single-quoted JS string literal.
    param([string]$Value)
    return $Value.Replace('\', '\\').Replace("'", "\'")
}

# ---------------------------------------------------------------------------
# JavaScript assertion snippets (returned values are JSON strings)
# ---------------------------------------------------------------------------

$overflowJs = @'
(function () {
  var sw = document.body ? document.body.scrollWidth : -1;
  var iw = window.innerWidth;
  return JSON.stringify({ ok: sw >= 0 && sw <= iw, scrollWidth: sw, innerWidth: iw });
})()
'@

$tabbarJs = @'
(function () {
  var tb = document.getElementById('mobile-tabbar');
  if (!tb) {
    return JSON.stringify({ ok: false, reason: '#mobile-tabbar not found' });
  }
  var r = tb.getBoundingClientRect();
  var iw = window.innerWidth;
  var ih = window.innerHeight;
  var problems = [];
  if (!(r.height >= 60 && r.height <= 75)) {
    problems.push('height=' + r.height.toFixed(1) + 'px outside [60,75]');
  }
  if (Math.abs(r.bottom - ih) > 2) {
    problems.push('bottom=' + r.bottom.toFixed(1) + ' vs innerHeight=' + ih);
  }
  var links = tb.querySelectorAll('a');
  var bad = 0;
  for (var i = 0; i < links.length; i++) {
    var lr = links[i].getBoundingClientRect();
    if (lr.right > iw || lr.left < 0) { bad++; }
  }
  if (bad > 0) {
    problems.push(bad + ' of ' + links.length + ' tab links overflow the viewport');
  }
  return JSON.stringify({
    ok: problems.length === 0,
    height: Math.round(r.height * 10) / 10,
    bottom: Math.round(r.bottom * 10) / 10,
    innerHeight: ih,
    linkCount: links.length,
    reason: problems.join('; ')
  });
})()
'@

$loginJsTemplate = @'
(function () {
  var u = document.querySelector('input[name="username"]');
  if (!u) { u = document.querySelector('input[type="text"], input[type="email"]'); }
  var p = document.querySelector('input[name="password"]');
  if (!p) { p = document.querySelector('input[type="password"]'); }
  if (!u || !p) { return JSON.stringify({ ok: false, reason: 'login inputs not found' }); }
  u.value = '__SMOKE_USER__';
  p.value = '__SMOKE_PASS__';
  try {
    u.dispatchEvent(new Event('input', { bubbles: true }));
    p.dispatchEvent(new Event('input', { bubbles: true }));
  } catch (e) { }
  var f = p.form;
  if (!f) { f = document.querySelector('form'); }
  if (!f) { return JSON.stringify({ ok: false, reason: 'login form not found' }); }
  f.submit();
  return JSON.stringify({ ok: true });
})()
'@

# ---------------------------------------------------------------------------
# Pages to check (student-facing)
# ---------------------------------------------------------------------------

$pages = @(
    '/',
    '/search/',
    '/planner/',
    '/planner/future/',
    '/planner/my/',
    '/planner/compare/',
    '/planner/batch-add/',
    '/planner/records/',
    '/planner/conflict/',
    '/reviews/',
    '/reviews/write/?course=CSC0005',
    '/graduation/',
    '/graduation/feasibility/',
    '/graduation/programs/',
    '/notifications/',
    '/me/',
    '/calendar-sync/',
    '/calendar-sync/themes/'
)

# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------

$cli = Get-Command agent-browser -ErrorAction SilentlyContinue
if ($null -eq $cli) {
    Write-Host "ERROR: agent-browser CLI not found on PATH. Install with: npm i -g agent-browser"
    exit 1
}

if (-not (Test-Path $ScreenshotDir)) {
    New-Item -ItemType Directory -Force -Path $ScreenshotDir | Out-Null
}
$resolvedShotDir = (Resolve-Path $ScreenshotDir).Path
$baseTrimmed = $BaseUrl.TrimEnd('/')

Write-Host "Base URL       : $baseTrimmed"
Write-Host "Screenshot dir : $resolvedShotDir"
Write-Host "Student user   : $StudentUser"
Write-Host ""

# ---------------------------------------------------------------------------
# Device emulation: iPhone 14 (mobile Safari UA so the site's UA-sniffing
# middleware serves the mobile templates), then force 390x844 at DPR 1 so
# screenshots stay readable. On Windows "agent-browser" resolves to the npm
# PowerShell shim, not a native exe, so the stop-parsing token (--%) does not
# apply and quoted multi-word args must not be routed through "batch" (the
# shim's argument forwarding mangles embedded double quotes under 5.1).
# Two plain invocations work reliably through the shim.
# ---------------------------------------------------------------------------

Write-Host "Setting device emulation (iPhone 14, 390x844, DPR 1)..."
& agent-browser set device 'iPhone 14' | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "WARNING: 'set device iPhone 14' returned exit code $LASTEXITCODE; pages may render with a desktop UA."
}
& agent-browser set viewport 390 844 1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "WARNING: 'set viewport 390 844 1' returned exit code $LASTEXITCODE."
}

# ---------------------------------------------------------------------------
# Login (eval-based, see DESCRIPTION for why snapshot refs are not used)
# ---------------------------------------------------------------------------

Write-Host "Logging in as $StudentUser ..."
& agent-browser open "$baseTrimmed/login/" | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: could not open $baseTrimmed/login/ (exit code $LASTEXITCODE). Is the server up?"
    exit 1
}
& agent-browser wait 1200 | Out-Null

$loginJs = $loginJsTemplate.Replace('__SMOKE_USER__', (ConvertTo-JsSingleQuoted $StudentUser))
$loginJs = $loginJs.Replace('__SMOKE_PASS__', (ConvertTo-JsSingleQuoted $StudentPass))
$loginResult = Invoke-BrowserEval -Script $loginJs

$loginOk = $false
if ($null -ne $loginResult -and $null -ne $loginResult.PSObject.Properties['ok']) {
    $loginOk = [bool]$loginResult.ok
}
if ($loginOk) {
    & agent-browser wait 1500 | Out-Null
} else {
    $reason = 'unparseable eval output'
    if ($null -ne $loginResult -and $null -ne $loginResult.PSObject.Properties['reason']) {
        $reason = $loginResult.reason
    }
    Write-Host "WARNING: login form submission may have failed ($reason). Continuing anyway."
}

$currentUrl = (@(& agent-browser get url) | ForEach-Object { "$_" }) -join ' '
if ($currentUrl -match '/login') {
    Write-Host "WARNING: still on the login page after submit; checks may run as an anonymous user."
}

# ---------------------------------------------------------------------------
# Per-page checks
# ---------------------------------------------------------------------------

$results = @()

foreach ($p in $pages) {
    $url = $baseTrimmed + $p
    $overflowOk = 'ERR'
    $tabbarOk = 'ERR'
    $notes = @()

    Write-Host "Checking $url ..."
    try {
        & agent-browser batch "open $url" "wait 1200" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "agent-browser failed to open the page (exit code $LASTEXITCODE)"
        }

        # Check 1: horizontal overflow
        $of = Invoke-BrowserEval -Script $overflowJs
        if ($null -ne $of -and $null -ne $of.PSObject.Properties['ok']) {
            if ($of.ok) { $overflowOk = 'Yes' } else { $overflowOk = 'No' }
            $notes += "scrollWidth=$($of.scrollWidth) innerWidth=$($of.innerWidth)"
        } else {
            $notes += "overflow eval returned unparseable output"
        }

        # Check 2: mobile tab bar geometry
        $tb = Invoke-BrowserEval -Script $tabbarJs
        if ($null -ne $tb -and $null -ne $tb.PSObject.Properties['ok']) {
            if ($tb.ok) { $tabbarOk = 'Yes' } else { $tabbarOk = 'No' }
            $tbReason = ''
            if ($null -ne $tb.PSObject.Properties['reason']) { $tbReason = "$($tb.reason)".Trim() }
            if ($tbReason.Length -gt 0) {
                $notes += "tabbar: $tbReason"
            } elseif ($null -ne $tb.PSObject.Properties['height']) {
                $notes += "tabbar h=$($tb.height)px links=$($tb.linkCount)"
            }
        } else {
            $notes += "tabbar eval returned unparseable output"
        }

        # Screenshot (a screenshot failure is noted but does not fail the checks)
        $name = $p.Trim('/')
        if ($name -eq '') { $name = 'home' }
        $name = ($name -replace '[^A-Za-z0-9]+', '_').Trim('_')
        $shotPath = Join-Path $resolvedShotDir ($name + '.png')
        & agent-browser screenshot $shotPath | Out-Null
        if ($LASTEXITCODE -ne 0) {
            $notes += "screenshot failed (exit code $LASTEXITCODE)"
        }
    } catch {
        $notes += "page error: $($_.Exception.Message)"
    }

    $results += [pscustomobject]@{
        Page       = $p
        OverflowOK = $overflowOk
        TabbarOK   = $tabbarOk
        Notes      = ($notes -join '; ')
    }
}

# ---------------------------------------------------------------------------
# Cleanup and summary
# ---------------------------------------------------------------------------

& agent-browser close | Out-Null

Write-Host ""
Write-Host "=== Mobile smoke test summary ==="
$results | Format-Table -Property Page, OverflowOK, TabbarOK, Notes -AutoSize -Wrap | Out-String -Width 220 | Write-Host

$failed = @($results | Where-Object { $_.OverflowOK -ne 'Yes' -or $_.TabbarOK -ne 'Yes' })
if ($failed.Count -gt 0) {
    Write-Host "FAIL: $($failed.Count) of $($results.Count) pages failed at least one check."
    exit 1
}
Write-Host "PASS: all $($results.Count) pages passed both checks."
exit 0
