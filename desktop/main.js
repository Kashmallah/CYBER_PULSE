const electron = require('electron');
const { app, BrowserWindow, ipcMain } = (typeof electron === 'object' && electron) ? electron : {};
const path = require('path');
const { spawn } = require('child_process');
const fs = require('fs');
const http = require('http');

const logFile = path.join(__dirname, 'electron_run.log');
function elLog(...args) {
  try {
    fs.appendFileSync(logFile, `[${new Date().toISOString()}] ${args.join(' ')}\n`);
  } catch (e) {}
}

elLog('Electron process started. Pid:', process.pid, 'Argv:', process.argv.join(' '));
process.on('uncaughtException', (err) => elLog('UncaughtException:', err.stack || err));
process.on('unhandledRejection', (err) => elLog('UnhandledRejection:', err ? (err.stack || err) : 'unknown'));

let mainWindow;
let snifferProcess = null;
let serverProcess = null;

const isDev = process.env.NODE_ENV === 'development' || (app && !app.isPackaged);

let isDashboardLoaded = false;
let retryTimer = null;

const splashHtml = `<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>CYBER PULSE Central SOC Master Platform</title>
  <style>
    body {
      margin: 0;
      height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      background: #0a0d14;
      color: #f8fafc;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
      user-select: none;
      overflow: hidden;
    }
    .badge {
      width: 76px;
      height: 76px;
      border-radius: 18px;
      background: linear-gradient(135deg, #0ea5e9, #06b6d4, #3b82f6);
      display: flex;
      align-items: center;
      justify-content: center;
      box-shadow: 0 0 35px rgba(6, 182, 212, 0.45);
      margin-bottom: 22px;
    }
    .badge svg { width: 42px; height: 42px; fill: white; }
    h1 {
      font-size: 19px;
      font-weight: 700;
      letter-spacing: 0.15em;
      color: #38bdf8;
      margin: 0 0 8px 0;
      text-transform: uppercase;
    }
    p {
      font-size: 12px;
      color: #94a3b8;
      margin: 0 0 24px 0;
      letter-spacing: 0.05em;
    }
    .loader {
      width: 220px;
      height: 4px;
      background: #1e293b;
      border-radius: 9999px;
      overflow: hidden;
      position: relative;
    }
    .loader-bar {
      width: 100%;
      height: 100%;
      background: linear-gradient(90deg, #06b6d4, #3b82f6, #06b6d4);
      background-size: 200% 100%;
      animation: slide 1.5s infinite linear;
    }
    @keyframes slide {
      0% { transform: translateX(-100%); }
      100% { transform: translateX(100%); }
    }
  </style>
</head>
<body>
  <div class="badge">
    <svg viewBox="0 0 24 24"><path d="M12 1L3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 2.18l7 3.12v4.7c0 4.67-3.13 9.04-7 10.15-3.87-1.11-7-5.48-7-10.15V6.3l7-3.12zM11 7v6h2V7h-2zm0 8v2h2v-2h-2z"/></svg>
  </div>
  <h1>CYBER PULSE SOC MASTER</h1>
  <p>Connecting to Central Security Core...</p>
  <div class="loader"><div class="loader-bar"></div></div>
</body>
</html>`;

function loadServerDashboard() {
  elLog('loadServerDashboard called. isDashboardLoaded:', isDashboardLoaded);
  if (isDashboardLoaded) return;
  const checkUrl = 'http://127.0.0.1:8000/api/fleet/endpoints';
  const targetUrl = 'http://127.0.0.1:8000/server';
  let attempts = 0;
  const maxAttempts = 30;

  function tryConnect() {
    elLog('tryConnect attempt:', attempts);
    if (isDashboardLoaded) return;
    attempts++;

    let hasHandled = false;
    const req = http.get(checkUrl, (res) => {
      elLog('http.get response status:', res.statusCode);
      if (hasHandled) return;
      hasHandled = true;

      if (res.statusCode === 200 || res.statusCode === 304) {
        if (!isDashboardLoaded) {
          isDashboardLoaded = true;
          if (retryTimer) clearTimeout(retryTimer);
          elLog('[Electron] SOC Backend ready. Loading SOC Master Dashboard URL:', targetUrl);
          if (mainWindow && !mainWindow.isDestroyed()) {
            mainWindow.loadURL(targetUrl).catch(e => elLog('loadURL error:', e));
            mainWindow.show();
          }
        }
      } else {
        scheduleRetry();
      }
    });

    req.on('error', (err) => {
      elLog('http.get error:', err.message);
      if (hasHandled) return;
      hasHandled = true;
      if (!serverProcess) {
        startBackendServer();
      }
      scheduleRetry();
    });

    req.setTimeout(1200, () => {
      req.destroy();
      if (!hasHandled) {
        hasHandled = true;
        scheduleRetry();
      }
    });
  }

  function scheduleRetry() {
    if (isDashboardLoaded) return;
    if (retryTimer) clearTimeout(retryTimer);
    if (attempts < maxAttempts && mainWindow && !mainWindow.isDestroyed()) {
      retryTimer = setTimeout(tryConnect, 800);
    } else if (mainWindow && !mainWindow.isDestroyed() && !isDashboardLoaded) {
      isDashboardLoaded = true;
      mainWindow.loadURL(targetUrl);
    }
  }

  // Poll until ready; spawns backend if first check fails
  tryConnect();
}

function createWindow() {
  const iconPath = path.join(__dirname, 'cyberpulse_server.ico');
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 700,
    backgroundColor: '#0a0d14',
    title: 'CYBER PULSE Central SOC Master Platform',
    icon: fs.existsSync(iconPath) ? iconPath : undefined,
    webPreferences: {
      nodeIntegration: true,
      contextIsolation: false,
      webSecurity: false
    },
    show: true
  });

  const args = process.argv;
  const isClientMode = args.includes('--mode=client');

  if (isClientMode) {
    mainWindow.setTitle('CYBER PULSE Endpoint Client Enclave & Shield');
    mainWindow.loadURL('http://localhost:5174/client').catch(() => {
      mainWindow.loadURL('http://localhost:8000/client');
    });
  } else {
    mainWindow.setTitle('CYBER PULSE Central SOC Master Platform');
    // Direct fast load of SOC Master dashboard
    mainWindow.loadURL('http://127.0.0.1:8000/server').catch(() => {
      mainWindow.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(splashHtml));
      loadServerDashboard();
    });
  }

  mainWindow.once('ready-to-show', () => {
    elLog('mainWindow ready-to-show fired');
    mainWindow.show();
  });

  mainWindow.webContents.on('did-finish-load', () => {
    elLog('mainWindow did-finish-load:', mainWindow.webContents.getURL());
    mainWindow.show();
  });

  mainWindow.webContents.on('did-fail-load', (e, code, desc, url) => {
    elLog('mainWindow did-fail-load:', code, desc, url);
  });

  mainWindow.on('closed', () => {
    elLog('mainWindow closed event');
    mainWindow = null;
    cleanupProcesses();
  });
}

function getPythonExe() {
  const possiblePaths = [
    process.env.PYTHON,
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python310', 'python.exe'),
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python311', 'python.exe'),
    path.join(process.env.LOCALAPPDATA || '', 'Programs', 'Python', 'Python312', 'python.exe'),
    'C:\\Python310\\python.exe',
    'python'
  ];
  for (const p of possiblePaths) {
    if (p && (fs.existsSync(p) || p === 'python')) return p;
  }
  return 'python';
}

function startBackgroundSniffer(clientId = 'win-prod-01', osType = 'windows') {
  if (snifferProcess) return;
  const rootDir = path.resolve(__dirname, '..');
  let snifferScript = path.join(rootDir, 'sniffer', 'live_sniffer.py');
  if (!fs.existsSync(snifferScript)) {
    snifferScript = path.join(rootDir, 'live_sniffer.py');
  }

  const pyExe = getPythonExe();
  console.log(`[Electron] Spawning live_sniffer.py child process (${clientId}, ${osType}) via ${pyExe}...`);
  try {
    snifferProcess = spawn(pyExe, [snifferScript, '--client_id', clientId, '--os_type', osType], {
      cwd: rootDir,
      stdio: ['ignore', 'pipe', 'pipe']
    });

    snifferProcess.on('error', (err) => {
      elLog(`[Electron] live_sniffer.py spawn error: ${err.message}`);
      snifferProcess = null;
    });

    snifferProcess.on('exit', (code) => {
      console.log(`[Electron] live_sniffer.py exited with code ${code}`);
      snifferProcess = null;
    });
  } catch (e) {
    elLog(`[Electron] Exception in startBackgroundSniffer: ${e.message}`);
    snifferProcess = null;
  }
}

function startBackendServer() {
  if (serverProcess) return;
  const rootDir = path.resolve(__dirname, '..');
  const serverScript = path.join(rootDir, 'backend', 'server_api.py');
  const pyExe = getPythonExe();

  console.log(`[Electron] Spawning backend server_api.py via ${pyExe}...`);
  try {
    serverProcess = spawn(pyExe, [serverScript], {
      cwd: rootDir,
      stdio: ['ignore', 'pipe', 'pipe']
    });

    if (serverProcess.stdout) {
      serverProcess.stdout.on('data', (d) => elLog('[FastAPI stdout]', d.toString().trim()));
    }
    if (serverProcess.stderr) {
      serverProcess.stderr.on('data', (d) => elLog('[FastAPI stderr]', d.toString().trim()));
    }

    serverProcess.on('error', (err) => {
      elLog(`[Electron] Failed to spawn server_api.py: ${err.message}`);
      serverProcess = null;
    });

    serverProcess.on('exit', (code) => {
      console.log(`[Electron] server_api.py exited with code ${code}`);
      serverProcess = null;
    });
  } catch (err) {
    elLog(`[Electron] Error in startBackendServer: ${err.message}`);
    serverProcess = null;
  }
}

function cleanupProcesses() {
  if (snifferProcess) {
    snifferProcess.kill();
    snifferProcess = null;
  }
  if (serverProcess) {
    serverProcess.kill();
    serverProcess = null;
  }
}

// IPC Handlers
if (ipcMain) {
  ipcMain.handle('get-autostart-status', async () => {
    if (process.platform === 'win32' || process.platform === 'darwin') {
      const settings = app.getLoginItemSettings();
      return settings.openAtLogin;
    }
    return false;
  });

  ipcMain.handle('set-autostart-status', async (event, enable) => {
    if (process.platform === 'win32' || process.platform === 'darwin') {
      app.setLoginItemSettings({
        openAtLogin: enable,
        openAsHidden: true
      });
      return true;
    } else if (process.platform === 'linux') {
      const autostartDir = path.join(process.env.HOME || '', '.config', 'autostart');
      const desktopFile = path.join(autostartDir, 'cyberpulse.desktop');
      if (enable) {
        if (!fs.existsSync(autostartDir)) fs.mkdirSync(autostartDir, { recursive: true });
        const content = `[Desktop Entry]\nType=Application\nExec=${process.execPath}\nHidden=false\nNoDisplay=false\nX-GNOME-Autostart-enabled=true\nName=CyberPulse\nComment=Cyber Pulse Endpoint Agent\n`;
        fs.writeFileSync(desktopFile, content);
      } else {
        if (fs.existsSync(desktopFile)) fs.unlinkSync(desktopFile);
      }
      return true;
    }
    return false;
  });

  ipcMain.handle('spawn-daemon', (event, { role, clientId, osType }) => {
    if (role === 'admin') {
      startBackendServer();
    } else {
      startBackgroundSniffer(clientId, osType);
    }
    return true;
  });
}

if (app) {
  app.whenReady().then(() => {
    elLog('app.whenReady fired');
    createWindow();

    app.on('activate', () => {
      if (BrowserWindow.getAllWindows().length === 0) createWindow();
    });
  });

  app.on('window-all-closed', () => {
    elLog('app window-all-closed fired');
    cleanupProcesses();
    if (process.platform !== 'darwin') {
      app.quit();
    }
  });

  app.on('will-quit', () => {
    elLog('app will-quit fired');
  });
} else {
  elLog('ERROR: app is falsy!');
}
