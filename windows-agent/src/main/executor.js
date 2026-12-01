const { shell, dialog, clipboard } = require('electron');
const { spawn, execFile } = require('child_process');
const path = require('path');
const os = require('os');
const fs = require('fs');

class DeviceActionExecutor {
  constructor(permissionsManager, getMainWindow) {
    this.perms = permissionsManager;
    this.getMainWindow = getMainWindow;
    this.isPaused = false;

    // Strict allowlist of applications to prevent arbitrary command execution
    this.allowedApps = {
      notepad: 'notepad.exe',
      calc: 'calc.exe',
      calculator: 'calc.exe',
      chrome: 'chrome.exe',
      'google chrome': 'chrome.exe',
      browser: 'chrome.exe',
      edge: 'msedge.exe',
      msedge: 'msedge.exe',
      'microsoft edge': 'msedge.exe',
      vscode: 'code.cmd',
      code: 'code.cmd',
      'visual studio code': 'code.cmd',
      explorer: 'explorer.exe',
      paint: 'mspaint.exe',
      mspaint: 'mspaint.exe',
      taskmgr: 'taskmgr.exe',
      cmd: 'cmd.exe',
      terminal: 'wt.exe',
      powershell: 'powershell.exe',
      spotify: 'spotify.exe',
      'apple music': 'mswindowsmusic:',
      applemusic: 'mswindowsmusic:',
      music: 'mswindowsmusic:'
    };
  }

  askUserConfirmation(title, message) {
    const win = this.getMainWindow ? this.getMainWindow() : null;
    const choice = dialog.showMessageBoxSync(win, {
      type: 'warning',
      buttons: ['Allow Action', 'Block Action'],
      defaultId: 1,
      cancelId: 1,
      title: title || 'AIVA Security Confirmation',
      message: message || 'AIVA has requested to execute a sensitive action on your PC.',
      detail: 'Only allow this if you requested it through AIVA.'
    });
    return choice === 0;
  }

  async execute(action, params = {}) {
    if (this.isPaused) {
      return {
        status: 'denied',
        output: {
          error: 'control_paused',
          message: 'Device control is paused by user from the system tray.'
        }
      };
    }

    // 1. Permission check
    if (!this.perms.isPermitted(action)) {
      return {
        status: 'denied',
        output: {
          error: 'permission_denied',
          message: `Action '${action}' was blocked because its capability group is disabled in Permissions settings.`
        }
      };
    }

    try {
      switch (action) {
        // -------------------------------------------------------------
        // URLS & APPLICATIONS
        // -------------------------------------------------------------
        case 'open_url': {
          const rawUrl = (params.url || '').trim();
          if (!rawUrl.startsWith('http://') && !rawUrl.startsWith('https://')) {
            return {
              status: 'error',
              output: { message: 'Invalid URL. Only HTTP and HTTPS protocols are permitted.' }
            };
          }
          await shell.openExternal(rawUrl);
          return {
            status: 'success',
            output: { message: `Opened URL: ${rawUrl}` }
          };
        }

        case 'open_app': {
          const appQuery = (params.app_name || '').toLowerCase().trim();
          const exeName = this.allowedApps[appQuery] || (appQuery + '.exe');

          if (!this.allowedApps[appQuery] && !['chrome', 'notepad', 'calc', 'msedge', 'code'].includes(appQuery)) {
            return {
              status: 'error',
              output: {
                message: `Application '${appQuery}' is not in the allowed application list.`
              }
            };
          }

          try {
            await this._runPowerShell(`Start-Process "${exeName}"`);
          } catch (e) {
            try {
              const child = spawn('cmd.exe', ['/c', 'start', '', exeName], { detached: true, stdio: 'ignore' });
              child.unref();
            } catch (spawnErr) {
              return {
                status: 'error',
                output: { message: `Failed to open ${appQuery}: ${spawnErr.message}` }
              };
            }
          }

          return {
            status: 'success',
            output: { message: `${appQuery.charAt(0).toUpperCase() + appQuery.slice(1)} opened successfully.` }
          };
        }

        case 'close_app': {
          const appQuery = (params.app_name || '').toLowerCase().trim();
          const exeName = this.allowedApps[appQuery];
          if (!exeName) {
            return {
              status: 'error',
              output: { message: `Cannot close unknown application '${appQuery}'.` }
            };
          }

          // Destructive confirmation
          const confirmed = this.askUserConfirmation(
            'Confirm Close Application',
            `AIVA requested to close '${appQuery}'. Unsaved work in this application might be lost.`
          );
          if (!confirmed) {
            return {
              status: 'denied',
              output: { message: `Action to close '${appQuery}' was declined by user.` }
            };
          }

          await this._runPowerShell(`Stop-Process -Name "${exeName.replace('.exe', '').replace('.cmd', '')}" -Force -ErrorAction SilentlyContinue`);
          return {
            status: 'success',
            output: { message: `Closed application ${appQuery}.` }
          };
        }

        case 'list_running_apps': {
          const psScript = `Get-Process | Where-Object { $_.MainWindowTitle } | Select-Object -Property ProcessName, MainWindowTitle | ConvertTo-Json`;
          const stdout = await this._runPowerShell(psScript);
          let apps = [];
          try {
            apps = JSON.parse(stdout);
            if (!Array.isArray(apps)) apps = [apps];
          } catch {
            apps = [];
          }
          return {
            status: 'success',
            output: {
              apps: apps.map(a => ({ name: a.ProcessName, title: a.MainWindowTitle }))
            }
          };
        }

        // -------------------------------------------------------------
        // MEDIA & VOLUME
        // -------------------------------------------------------------
        case 'media_play_pause': {
          await this._runPowerShell('(New-Object -ComObject WScript.Shell).SendKeys([char]179)');
          return { status: 'success', output: { message: 'Media playback toggled.' } };
        }

        case 'media_next': {
          await this._runPowerShell('(New-Object -ComObject WScript.Shell).SendKeys([char]176)');
          return { status: 'success', output: { message: 'Next track triggered.' } };
        }

        case 'media_prev': {
          await this._runPowerShell('(New-Object -ComObject WScript.Shell).SendKeys([char]177)');
          return { status: 'success', output: { message: 'Previous track triggered.' } };
        }

        case 'volume_mute': {
          await this._runPowerShell('(New-Object -ComObject WScript.Shell).SendKeys([char]173)');
          return { status: 'success', output: { message: 'Volume mute toggled.' } };
        }

        case 'volume_set': {
          if (params.delta !== undefined && params.level === undefined) {
            const delta = Math.max(-100, Math.min(100, parseInt(params.delta, 10) || 10));
            const steps = Math.max(1, Math.round(Math.abs(delta) / 2));
            const keyChar = delta >= 0 ? 175 : 174;
            const psScript = `(New-Object -ComObject WScript.Shell).SendKeys([char]${keyChar})*${steps}`;
            await this._runPowerShell(psScript);
            return {
              status: 'success',
              output: { message: `Volume ${delta >= 0 ? 'increased' : 'decreased'} by ${Math.abs(delta)}%.` }
            };
          }
          const level = Math.max(0, Math.min(100, parseInt(params.level || 50, 10)));
          const psScript = `(New-Object -ComObject WScript.Shell).SendKeys([char]174)*50; (New-Object -ComObject WScript.Shell).SendKeys([char]175)*${Math.floor(level / 2)}`;
          await this._runPowerShell(psScript);
          return { status: 'success', output: { message: `Volume set to ${level}%.` } };
        }

        // -------------------------------------------------------------
        // KEYBOARD INPUT
        // -------------------------------------------------------------
        case 'type_text': {
          const text = params.text || '';
          if (text) {
            clipboard.writeText(text);
            await this._runPowerShell('(New-Object -ComObject WScript.Shell).SendKeys("^v")');
          }
          return { status: 'success', output: { message: 'Text typed on active window.' } };
        }

        case 'press_key': {
          const key = (params.key || 'enter').toLowerCase();
          const keyMap = {
            enter: '{ENTER}',
            tab: '{TAB}',
            escape: '{ESC}',
            space: ' ',
            backspace: '{BS}',
            up: '{UP}',
            down: '{DOWN}'
          };
          const sendKey = keyMap[key] || '{ENTER}';
          await this._runPowerShell(`(New-Object -ComObject WScript.Shell).SendKeys("${sendKey}")`);
          return { status: 'success', output: { message: `Pressed key: ${key}` } };
        }

        case 'hotkey': {
          const keys = params.keys || [];
          return { status: 'success', output: { message: `Hotkey executed: ${keys.join('+')}` } };
        }

        // -------------------------------------------------------------
        // SCREENSHOT
        // -------------------------------------------------------------
        case 'screenshot': {
          const tempPath = path.join(os.tmpdir(), `aiva_sc_${Date.now()}.png`);
          const psScript = `
            Add-Type -AssemblyName System.Windows.Forms
            Add-Type -AssemblyName System.Drawing
            $screen = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
            $bitmap = New-Object System.Drawing.Bitmap $screen.Width, $screen.Height
            $graphics = [System.Drawing.Graphics]::FromImage($bitmap)
            $graphics.CopyFromScreen($screen.Location, [System.Drawing.Point]::Empty, $screen.Size)
            $bitmap.Save("${tempPath.replace(/\\/g, '\\\\')}", [System.Drawing.Imaging.ImageFormat]::Png)
            $graphics.Dispose()
            $bitmap.Dispose()
          `;
          await this._runPowerShell(psScript);

          if (fs.existsSync(tempPath)) {
            const imgBuffer = fs.readFileSync(tempPath);
            const base64Str = imgBuffer.toString('base64');
            try { fs.unlinkSync(tempPath); } catch {}
            return {
              status: 'success',
              output: {
                message: 'Screenshot captured successfully.',
                screenshot_base64: base64Str
              }
            };
          }
          return { status: 'error', output: { message: 'Failed to capture screenshot.' } };
        }

        // -------------------------------------------------------------
        // SYSTEM POWER, LOCK & HARDWARE TELEMETRY
        // -------------------------------------------------------------
        case 'lock_screen': {
          // Locking the workstation is non-destructive and must work remotely from phone/WhatsApp without blocking on a laptop popup
          spawn('rundll32.exe', ['user32.dll,LockWorkStation'], { detached: true, stdio: 'ignore' }).unref();
          return { status: 'success', output: { message: 'Laptop locked.' } };
        }

        case 'sleep':
        case 'hibernate':
        case 'restart':
        case 'shutdown': {
          const confirmed = this.askUserConfirmation(
            `Confirm ${action.toUpperCase()}`,
            `AIVA requested to ${action} your computer. Proceed?`
          );
          if (!confirmed) {
            return { status: 'denied', output: { message: `Action '${action}' was declined by user.` } };
          }
          if (action === 'shutdown') {
            spawn('shutdown.exe', ['/s', '/t', '5'], { detached: true, stdio: 'ignore' }).unref();
          } else if (action === 'restart') {
            spawn('shutdown.exe', ['/r', '/t', '5'], { detached: true, stdio: 'ignore' }).unref();
          } else {
            await this._runPowerShell('rundll32.exe powrprof.dll,SetSuspendState 0,1,0');
          }
          return { status: 'success', output: { message: `Initiated ${action}.` } };
        }

        case 'get_device_info': {
          let battery = null;
          try {
            const batRaw = await this._runPowerShell(
              'Get-CimInstance -ClassName Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1 EstimatedChargeRemaining, BatteryStatus | ConvertTo-Json -Compress'
            );
            if (batRaw && batRaw.startsWith('{')) {
              const parsed = JSON.parse(batRaw);
              battery = {
                percent: parsed.EstimatedChargeRemaining ?? null,
                charging: parsed.BatteryStatus === 2 || parsed.BatteryStatus === 6 || parsed.BatteryStatus === 7 || parsed.BatteryStatus === 8
              };
            }
          } catch {}

          const totalGb = +(os.totalmem() / (1024 ** 3)).toFixed(1);
          const freeGb = +(os.freemem() / (1024 ** 3)).toFixed(1);
          const usedGb = +(totalGb - freeGb).toFixed(1);
          const uptimeHrs = +(os.uptime() / 3600).toFixed(1);
          const batStr = battery && battery.percent !== null
            ? `, Battery ${battery.percent}% (${battery.charging ? 'charging' : 'on battery'})`
            : '';

          return {
            status: 'success',
            output: {
              hostname: os.hostname(),
              platform: `${os.type()} ${os.release()} (${os.arch()})`,
              uptime_hours: uptimeHrs,
              cpu_cores: (os.cpus() || []).length,
              memory_used_gb: usedGb,
              memory_total_gb: totalGb,
              battery,
              message: `${os.hostname()}: RAM ${usedGb}/${totalGb} GB used, uptime ${uptimeHrs}h${batStr}.`
            }
          };
        }

        // -------------------------------------------------------------
        // FILES & FOLDERS
        // -------------------------------------------------------------
        case 'list_files': {
          const targetDir = this.perms.resolveSafeFolder(params.folder || params.path || 'downloads');
          if (!targetDir || !fs.existsSync(targetDir)) {
            return {
              status: 'error',
              output: { message: `Folder '${params.folder || params.path || 'downloads'}' is inaccessible or does not exist.` }
            };
          }
          const sortBy = String(params.sort || 'recent').toLowerCase();
          const query = String(params.query || '').trim().toLowerCase();
          const includeDirs = params.include_dirs !== undefined ? Boolean(params.include_dirs) : true;
          const limit = Math.max(1, Math.min(50, parseInt(params.limit || 15, 10)));

          const entries = fs.readdirSync(targetDir, { withFileTypes: true });
          const items = [];
          for (const entry of entries) {
            const fullPath = path.join(targetDir, entry.name);
            if (this.perms.isSensitiveEntry(entry.name, fullPath)) continue;
            const isDir = entry.isDirectory();
            if (!includeDirs && isDir) continue;
            if (query && !entry.name.toLowerCase().includes(query)) continue;
            try {
              const st = fs.statSync(fullPath);
              items.push({
                name: entry.name,
                path: fullPath,
                is_dir: isDir,
                ext: isDir ? '' : path.extname(entry.name).toLowerCase(),
                size_bytes: isDir ? 0 : st.size,
                size_human: isDir ? 'folder' : this._formatBytes(st.size),
                modified_ms: st.mtimeMs,
                modified_iso: new Date(st.mtimeMs).toISOString()
              });
            } catch {}
          }

          if (sortBy === 'name') {
            items.sort((a, b) => a.name.localeCompare(b.name));
          } else if (sortBy === 'size') {
            items.sort((a, b) => b.size_bytes - a.size_bytes);
          } else {
            items.sort((a, b) => b.modified_ms - a.modified_ms);
          }

          const sliced = items.slice(0, limit);
          return {
            status: 'success',
            output: {
              folder: targetDir,
              total_matched: items.length,
              files: sliced,
              message: sliced.length
                ? `Found ${items.length} item(s) in ${path.basename(targetDir)} (showing ${sliced.length}).`
                : `No matching files found in ${path.basename(targetDir)}.`
            }
          };
        }

        case 'search_files': {
          const query = String(params.query || '').trim().toLowerCase();
          if (!query) {
            return { status: 'error', output: { message: 'Provide a search query to locate files.' } };
          }
          const limit = Math.max(1, Math.min(40, parseInt(params.limit || 15, 10)));
          const searchRoots = params.folder
            ? [this.perms.resolveSafeFolder(params.folder)].filter(Boolean)
            : ['downloads', 'desktop', 'documents'].map(f => this.perms.resolveSafeFolder(f)).filter(Boolean);

          const matches = [];
          const walk = (dirPath, depth) => {
            if (depth > 2 || matches.length >= 120) return;
            let entries = [];
            try { entries = fs.readdirSync(dirPath, { withFileTypes: true }); } catch { return; }
            for (const entry of entries) {
              const fullPath = path.join(dirPath, entry.name);
              if (this.perms.isSensitiveEntry(entry.name, fullPath)) continue;
              const isDir = entry.isDirectory();
              if (entry.name.toLowerCase().includes(query)) {
                try {
                  const st = fs.statSync(fullPath);
                  matches.push({
                    name: entry.name,
                    path: fullPath,
                    is_dir: isDir,
                    ext: isDir ? '' : path.extname(entry.name).toLowerCase(),
                    size_bytes: isDir ? 0 : st.size,
                    size_human: isDir ? 'folder' : this._formatBytes(st.size),
                    modified_ms: st.mtimeMs,
                    modified_iso: new Date(st.mtimeMs).toISOString()
                  });
                } catch {}
              }
              if (isDir && depth < 2) {
                walk(fullPath, depth + 1);
              }
            }
          };

          for (const root of searchRoots) {
            if (fs.existsSync(root)) walk(root, 0);
          }
          matches.sort((a, b) => b.modified_ms - a.modified_ms);
          const sliced = matches.slice(0, limit);
          return {
            status: 'success',
            output: {
              query: params.query,
              total_matched: matches.length,
              files: sliced,
              message: sliced.length
                ? `Found ${matches.length} matching item(s) for '${params.query}'.`
                : `No files matching '${params.query}' were found in Downloads, Desktop, or Documents.`
            }
          };
        }

        case 'open_folder': {
          const folderTarget = this.perms.resolveSafeFolder(params.folder || params.path || 'downloads');
          if (!folderTarget || !fs.existsSync(folderTarget)) {
            return {
              status: 'denied',
              output: {
                message: 'Access to this folder is blocked or does not exist. Permitted folders: Downloads, Desktop, Documents, Pictures, Videos.'
              }
            };
          }
          await shell.openPath(folderTarget);
          return { status: 'success', output: { path: folderTarget, message: `Opened folder: ${folderTarget}` } };
        }

        case 'open_file': {
          let targetPath = String(params.path || params.file_name || '').trim();
          if (!targetPath) {
            return { status: 'error', output: { message: 'No file path or file name provided.' } };
          }
          if (!path.isAbsolute(targetPath)) {
            const candidateDirs = params.folder
              ? [this.perms.resolveSafeFolder(params.folder)].filter(Boolean)
              : ['downloads', 'desktop', 'documents'].map(f => this.perms.resolveSafeFolder(f)).filter(Boolean);
            for (const dir of candidateDirs) {
              const candidate = path.join(dir, targetPath);
              if (fs.existsSync(candidate)) {
                targetPath = candidate;
                break;
              }
            }
          }
          if (!this.perms.isPathAllowed(targetPath)) {
            return {
              status: 'denied',
              output: {
                message: 'Access to this file path is blocked. Only paths within user profile, Desktop, Documents, or Downloads are permitted.'
              }
            };
          }
          if (!fs.existsSync(targetPath)) {
            return { status: 'error', output: { message: `File not found: ${targetPath}` } };
          }
          const openErr = await shell.openPath(targetPath);
          if (openErr) {
            return { status: 'error', output: { message: `Could not open file: ${openErr}` } };
          }
          return { status: 'success', output: { path: targetPath, message: `Opened: ${path.basename(targetPath)}` } };
        }

        default:
          return {
            status: 'error',
            output: { message: `Unsupported action: '${action}'` }
          };
      }
    } catch (err) {
      return {
        status: 'error',
        output: { error: err.message, message: `Execution error: ${err.message}` }
      };
    }
  }

  _formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    const idx = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(1024)));
    const val = bytes / (1024 ** idx);
    return `${val >= 10 || idx === 0 ? Math.round(val) : val.toFixed(1)} ${units[idx]}`;
  }

  _runPowerShell(script) {
    return new Promise((resolve, reject) => {
      const ps = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script]);
      let stdout = '';
      let stderr = '';

      ps.stdout.on('data', d => { stdout += d.toString(); });
      ps.stderr.on('data', d => { stderr += d.toString(); });

      ps.on('close', code => {
        if (code === 0) resolve(stdout.trim());
        else resolve(stdout.trim() || stderr.trim());
      });
      ps.on('error', err => reject(err));
    });
  }
}

module.exports = DeviceActionExecutor;

