const fs = require('fs');
const path = require('path');
const os = require('os');
const { app } = require('electron');

class PermissionsManager {
  constructor() {
    this.permsPath = path.join(app.getPath('userData'), 'permissions.json');
    this.permissions = this._load();
    this.allowedRoots = [
      path.resolve(os.homedir()),
      path.resolve(app.getPath('desktop')),
      path.resolve(app.getPath('documents')),
      path.resolve(app.getPath('downloads'))
    ];
  }

  _load() {
    try {
      if (fs.existsSync(this.permsPath)) {
        const raw = fs.readFileSync(this.permsPath, 'utf8');
        return JSON.parse(raw);
      }
    } catch (e) {
      console.error('[Permissions] Failed to read permissions config:', e);
    }
    // Sane assistant defaults: desktop productivity & safe remote screen lock enabled; shutdown/restart guarded
    return {
      open_apps: true,
      open_apps_urls: true,
      media_volume: true,
      keyboard_input: true,
      files: true,
      file_access: true,
      screenshot: true,
      lock_screen: true,
      system_info: true,
      system_power: false,
      power_control: false
    };
  }

  _save() {
    try {
      fs.writeFileSync(this.permsPath, JSON.stringify(this.permissions, null, 2), 'utf8');
    } catch (e) {
      console.error('[Permissions] Failed to save permissions config:', e);
    }
  }

  getAll() {
    return { ...this.permissions };
  }

  set(key, value) {
    const bVal = Boolean(value);
    this.permissions[key] = bVal;
    if (key === 'open_apps') this.permissions.open_apps_urls = bVal;
    if (key === 'open_apps_urls') this.permissions.open_apps = bVal;
    if (key === 'files') this.permissions.file_access = bVal;
    if (key === 'file_access') this.permissions.files = bVal;
    if (key === 'system_power') this.permissions.power_control = bVal;
    if (key === 'power_control') this.permissions.system_power = bVal;
    this._save();
  }

  setAll(newPerms) {
    for (const key of Object.keys(newPerms)) {
      this.permissions[key] = Boolean(newPerms[key]);
    }
    if (newPerms.open_apps !== undefined) this.permissions.open_apps_urls = Boolean(newPerms.open_apps);
    if (newPerms.open_apps_urls !== undefined) this.permissions.open_apps = Boolean(newPerms.open_apps_urls);
    if (newPerms.file_access !== undefined) this.permissions.files = Boolean(newPerms.file_access);
    if (newPerms.files !== undefined) this.permissions.file_access = Boolean(newPerms.files);
    if (newPerms.power_control !== undefined) this.permissions.system_power = Boolean(newPerms.power_control);
    if (newPerms.system_power !== undefined) this.permissions.power_control = Boolean(newPerms.system_power);
    this._save();
  }

  isPermitted(action) {
    switch (action) {
      case 'open_url':
      case 'open_app':
      case 'list_running_apps':
      case 'close_app':
        return Boolean(this.permissions.open_apps ?? this.permissions.open_apps_urls ?? true);

      case 'media_play_pause':
      case 'media_next':
      case 'media_prev':
      case 'volume_set':
      case 'volume_mute':
        return Boolean(this.permissions.media_volume ?? true);

      case 'type_text':
      case 'press_key':
      case 'hotkey':
        return Boolean(this.permissions.keyboard_input);

      case 'screenshot':
        return Boolean(this.permissions.screenshot);

      case 'get_device_info':
      case 'system_info':
        return Boolean(this.permissions.system_info ?? true);

      case 'lock_screen':
        return Boolean(this.permissions.lock_screen ?? true) || Boolean(this.permissions.system_power ?? this.permissions.power_control);

      case 'sleep':
      case 'restart':
      case 'shutdown':
      case 'hibernate':
      case 'system_power':
        return Boolean(this.permissions.system_power ?? this.permissions.power_control);

      case 'open_file':
      case 'open_folder':
      case 'list_files':
      case 'search_files':
        return Boolean(this.permissions.files ?? this.permissions.file_access ?? true);

      default:
        return false;
    }
  }

  resolveSafeFolder(folderHint) {
    const raw = String(folderHint || 'downloads').trim();
    const key = raw.toLowerCase();
    const known = {
      downloads: app.getPath('downloads'),
      download: app.getPath('downloads'),
      desktop: app.getPath('desktop'),
      documents: app.getPath('documents'),
      docs: app.getPath('documents'),
      pictures: app.getPath('pictures'),
      photos: app.getPath('pictures'),
      videos: app.getPath('videos'),
      music: app.getPath('music'),
      home: os.homedir(),
      user: os.homedir(),
    };
    const candidate = known[key] || (path.isAbsolute(raw) ? raw : path.join(os.homedir(), raw));
    const resolved = path.resolve(candidate);
    if (!this.isPathAllowed(resolved)) {
      return null;
    }
    return resolved;
  }

  isSensitiveEntry(entryName, fullPath) {
    const nameLow = String(entryName || '').toLowerCase();
    const pathLow = String(fullPath || '').toLowerCase();
    if (!nameLow) return true;
    if (nameLow.startsWith('.')) return true;
    if (['desktop.ini', 'thumbs.db', 'ntuser.dat'].includes(nameLow)) return true;
    if (nameLow.endsWith('.key') || nameLow.endsWith('.pem') || nameLow.endsWith('.pfx') || nameLow === '.env') {
      return true;
    }
    if (pathLow.includes(`${path.sep}.ssh`) || pathLow.includes(`${path.sep}appdata${path.sep}`)) {
      return true;
    }
    return false;
  }

  isPathAllowed(filePath) {
    if (!filePath || typeof filePath !== 'string') return false;
    try {
      const normalized = path.resolve(filePath);
      return this.allowedRoots.some(root => normalized.startsWith(root));
    } catch {
      return false;
    }
  }
}

module.exports = PermissionsManager;

