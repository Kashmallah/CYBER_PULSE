import React, { useState, useEffect, useRef } from 'react';
import { Endpoint, ChatMessage, ShapFeature } from '../types';
import { Navbar } from './Navbar';
import { HologramShield } from './HologramShield';
import { ShapAttribution } from './ShapAttribution';
import { CopilotModal } from './CopilotModal';
import { ChatHub } from './ChatHub';
import { SettingsModal } from './SettingsModal';
import { LoginScreen } from './LoginScreen';
import { SplashScreen } from './SplashScreen';
import { Flame, Play, Shield, Activity, RefreshCw, Cpu, Wifi, CheckCircle, AlertTriangle, ShieldAlert, Power, AlertOctagon } from 'lucide-react';
import { useTheme } from '../utils/theme';

export const ClientDashboard: React.FC = () => {
  const [showSplash, setShowSplash] = useState<boolean>(() => sessionStorage.getItem('cp_client_splash_done') !== 'true');
  const [isLoggedIn, setIsLoggedIn] = useState<boolean>(() => sessionStorage.getItem('cp_client_is_logged_in') === 'true');
  const [clientNodeId, setClientNodeId] = useState<string>(() => {
    const saved = sessionStorage.getItem('cp_client_node_id');
    if (saved && !saved.toLowerCase().startsWith('win-desktop-') && !saved.toLowerCase().startsWith('win-laptop-')) {
      return saved;
    }
    return 'win-prod-01';
  });
  const { themeMode, isLight, setThemeMode, toggleLightDark } = useTheme();
  const [activeView, setActiveView] = useState<string>('client_hud');
  const [serverUrl, setServerUrl] = useState<string>(() => {
    const saved = localStorage.getItem('cp_server_url');
    if (saved) return saved;
    if (window.location.hostname && window.location.hostname !== 'localhost' && window.location.hostname !== '127.0.0.1') {
      return `${window.location.protocol}//${window.location.hostname}:8000`;
    }
    return 'http://10.97.25.2:8000';
  });
  const [geminiKey, setGeminiKey] = useState<string>(() => localStorage.getItem('cp_gemini_key') || '');
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);

  // Client Security & Sniffer Telemetry State
  const [clientShieldStatus, setClientShieldStatus] = useState<'SECURE' | 'THREAT_DETECTED' | 'ISOLATED'>('SECURE');
  const [clientAnomalyScore, setClientAnomalyScore] = useState(0.00031);
  const [clientActiveThreat, setClientActiveThreat] = useState<string | null>(null);
  const [mitigationAlert, setMitigationAlert] = useState<{ message: string; timestamp: string } | null>(null);
  const [remoteShutdownAlert, setRemoteShutdownAlert] = useState<{ countdown: number; message: string } | null>(null);
  const [updateToast, setUpdateToast] = useState<{ version: string; message: string } | null>(null);
  const [snifferStatus, setSnifferStatus] = useState<'active' | 'standby' | 'disconnected'>('disconnected');
  const [cpuUsage, setCpuUsage] = useState<number>(14.2);
  const [memoryUsage, setMemoryUsage] = useState<number>(42.0);
  const [networkLoad, setNetworkLoad] = useState<number>(1.8);

  const [clientShapFeatures, setClientShapFeatures] = useState<ShapFeature[]>([
    { name: 'pslist.nproc', value: 0.12, impact: 'positive' },
    { name: 'handles.nhandles', value: 0.28, impact: 'negative' },
    { name: 'malfind.ninjections', value: 0.05, impact: 'positive' },
    { name: 'Flow Packets/s', value: 0.08, impact: 'negative' },
    { name: 'SYN Flag Count', value: 0.02, impact: 'positive' },
  ]);

  // Messages & Endpoints for Chat
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [endpoints, setEndpoints] = useState<Endpoint[]>([]);

  const clientWsRef = useRef<WebSocket | null>(null);
  const clearCooldownUntilRef = useRef<number>(0);
  const dismissedMitigationMessageRef = useRef<string | null>(null);
  const clientNodeIdRef = useRef(clientNodeId);
  clientNodeIdRef.current = clientNodeId;
  const clientShieldStatusRef = useRef(clientShieldStatus);
  clientShieldStatusRef.current = clientShieldStatus;
  const clientActiveThreatRef = useRef(clientActiveThreat);
  clientActiveThreatRef.current = clientActiveThreat;
  const cpuRef = useRef(cpuUsage);
  cpuRef.current = cpuUsage;
  const memRef = useRef(memoryUsage);
  memRef.current = memoryUsage;
  const netRef = useRef(networkLoad);
  netRef.current = networkLoad;

  // Remote Shutdown Countdown Timer
  useEffect(() => {
    if (!remoteShutdownAlert || remoteShutdownAlert.countdown <= 0) return;
    const timer = setInterval(() => {
      setRemoteShutdownAlert(prev => {
        if (!prev) return null;
        if (prev.countdown <= 1) {
          clearInterval(timer);
          // Zero-second fallback force shutdown on countdown expiry
          if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
            clientWsRef.current.send(JSON.stringify({ action: 'force_shutdown' }));
          }
          return { ...prev, countdown: 0 };
        }
        return { ...prev, countdown: prev.countdown - 1 };
      });
    }, 1000);
    return () => clearInterval(timer);
  }, [remoteShutdownAlert?.countdown]);

  const handleAbortShutdown = async () => {
    if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
      clientWsRef.current.send(JSON.stringify({ action: 'abort_shutdown' }));
    }
    setRemoteShutdownAlert(null);
    try {
      await fetch(`${serverUrl}/api/fleet/endpoints/abort-shutdown/${clientNodeId}`, { method: 'POST' });
    } catch (e) {
      console.error('Failed to notify SOC server of shutdown abort:', e);
    }
    try {
      await fetch(`${serverUrl}/api/fleet/endpoints/reconnect/${clientNodeId}`, { method: 'POST' });
    } catch (e) { }
  };

  // Client Session Persistence
  useEffect(() => {
    if (isLoggedIn && clientNodeId) {
      sessionStorage.setItem('cp_client_is_logged_in', 'true');
      sessionStorage.setItem('cp_client_node_id', clientNodeId);
    }
  }, [isLoggedIn, clientNodeId]);

  // Listen to Central SOC Server Broadcasts
  useEffect(() => {
    if (!isLoggedIn) return;
    let ws: WebSocket | null = null;
    let reconnectTimer: any = null;

    const connectSoc = () => {
      try {
        const wsUrl = serverUrl.replace(/^http/, 'ws') + '/ws/soc';
        ws = new WebSocket(wsUrl);

        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            if (!data) return;

            const isCurrentNode = (targetId?: string) => {
              if (!targetId) return true;
              const clean = (s: string) => s.toLowerCase().replace(/^(win|lin)-/, '').replace(/[^a-z0-9]/g, '');
              const myId = (clientNodeIdRef.current || clientNodeId || '').trim();
              const tid = targetId.trim();
              if (tid.toLowerCase() === myId.toLowerCase()) return true;
              if (clean(tid) && clean(tid) === clean(myId)) return true;
              if (myId.toLowerCase().includes('win') && tid.toLowerCase().includes('win')) return true;
              if (myId.toLowerCase().includes('prod-01') && tid.toLowerCase().includes('prod-01')) return true;
              return false;
            };

            const isSuppressed = Date.now() < clearCooldownUntilRef.current;
            if (data.event === 'new_incident_alert' || data.event === 'incident_detected') {
              const target = data.endpoint_id || data.incident?.endpoint_id;
              if (isCurrentNode(target) && !isSuppressed) {
                setClientShieldStatus('THREAT_DETECTED');
                clientShieldStatusRef.current = 'THREAT_DETECTED';
                const threat = data.attack_name || data.incident?.attack_name || data.vector_key || 'ACTIVE ATTACK';
                setClientActiveThreat(threat);
                clientActiveThreatRef.current = threat;
                setClientAnomalyScore(data.anomaly_score || 0.0482);
                setCpuUsage(prev => Math.max(prev || 0, 84.6));
                setMemoryUsage(prev => Math.max(prev || 0, 78.4));
                setNetworkLoad(prev => Math.max(prev || 0, 18.6));
              }
            } else if (data.event === 'endpoint_status_changed' && isCurrentNode(data.endpoint_id)) {
              if (data.status === 'under_attack') {
                if (!isSuppressed) {
                  setClientShieldStatus('THREAT_DETECTED');
                  clientShieldStatusRef.current = 'THREAT_DETECTED';
                  const threat = data.attack_name || data.vector_key || clientActiveThreatRef.current || 'MALICIOUS ATTACK DETECTED';
                  setClientActiveThreat(threat);
                  clientActiveThreatRef.current = threat;
                }
              } else if (data.status === 'isolated') {
                setClientShieldStatus('ISOLATED');
                clientShieldStatusRef.current = 'ISOLATED';
                setClientActiveThreat('HOST IN NETWORK QUARANTINE');
                clientActiveThreatRef.current = 'HOST IN NETWORK QUARANTINE';
              } else if (data.status === 'online') {
                if (!clientActiveThreatRef.current) {
                  setClientShieldStatus('SECURE');
                  clientShieldStatusRef.current = 'SECURE';
                  setClientActiveThreat(null);
                }
              }
            } else if (data.event === 'endpoint_telemetry' && isCurrentNode(data.client_id || data.endpoint_id)) {
              if (data.status === 'under_attack') {
                if (!isSuppressed) {
                  setClientShieldStatus('THREAT_DETECTED');
                  clientShieldStatusRef.current = 'THREAT_DETECTED';
                  const threat = data.active_threat || data.vector_key || clientActiveThreatRef.current || 'MALICIOUS ATTACK DETECTED';
                  setClientActiveThreat(threat);
                  clientActiveThreatRef.current = threat;
                  if (data.cpu !== undefined) setCpuUsage(data.cpu);
                  if (data.memory !== undefined) setMemoryUsage(data.memory);
                  if (data.network !== undefined) setNetworkLoad(data.network);
                }
              } else if (data.status === 'online') {
                if (!clientActiveThreatRef.current) {
                  setClientShieldStatus('SECURE');
                  clientShieldStatusRef.current = 'SECURE';
                  setClientActiveThreat(null);
                }
              }
            } else if (data.event === 'incident_resolved' && isCurrentNode(data.endpoint_id)) {
              setClientShieldStatus('SECURE');
              clientShieldStatusRef.current = 'SECURE';
              setClientActiveThreat(null);
              clientActiveThreatRef.current = null;
              const msg = `SOAR Playbook executed: ${data.threat_name || 'Threat'} neutralized. Shield restored to SECURE.`;
              if (dismissedMitigationMessageRef.current !== msg) {
                setMitigationAlert({
                  message: msg,
                  timestamp: new Date().toLocaleTimeString()
                });
              }
            } else if (data.event === 'threat_cleared' && isCurrentNode(data.endpoint_id)) {
              setClientShieldStatus('SECURE');
              clientShieldStatusRef.current = 'SECURE';
              setClientActiveThreat(null);
              clientActiveThreatRef.current = null;
            } else if (data.event === 'endpoint_isolated' && isCurrentNode(data.endpoint_id)) {
              setClientShieldStatus('ISOLATED');
              clientShieldStatusRef.current = 'ISOLATED';
              setClientActiveThreat('HOST IN NETWORK QUARANTINE');
              clientActiveThreatRef.current = 'HOST IN NETWORK QUARANTINE';
            } else if (data.event === 'endpoint_reconnected' && isCurrentNode(data.endpoint_id)) {
              setClientShieldStatus('SECURE');
              clientShieldStatusRef.current = 'SECURE';
              setClientActiveThreat(null);
              clientActiveThreatRef.current = null;
            } else if (data.event === 'endpoint_shutdown' && isCurrentNode(data.endpoint_id)) {
              setRemoteShutdownAlert({ countdown: 20, message: 'Emergency Remote Host Shutdown initiated by SOC Master.' });
              if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
                clientWsRef.current.send(JSON.stringify({ action: 'initiate_shutdown', countdown: 20 }));
              }
            }
          } catch (e) { }
        };

        ws.onclose = () => {
          reconnectTimer = setTimeout(connectSoc, 4000);
        };
      } catch (e) { }
    };

    connectSoc();
    return () => {
      clearTimeout(reconnectTimer);
      if (ws) ws.close();
    };
  }, [isLoggedIn, serverUrl, clientNodeId]);

  // Fetch Chat & Endpoint Context from Server
  const fetchServerData = async () => {
    try {
      const [msgRes, epRes] = await Promise.allSettled([
        fetch(`${serverUrl}/api/chat/messages`).then(r => r.json()),
        fetch(`${serverUrl}/api/fleet/endpoints`).then(r => r.json())
      ]);
      if (msgRes.status === 'fulfilled' && msgRes.value?.messages) setMessages(msgRes.value.messages);
      if (epRes.status === 'fulfilled' && epRes.value?.endpoints) {
        setEndpoints(epRes.value.endpoints);
        const myId = (clientNodeIdRef.current || clientNodeId || '').trim();
        const clean = (s: string) => s.toLowerCase().replace(/^(win|lin)-/, '').replace(/[^a-z0-9]/g, '');
        const myEp = epRes.value.endpoints.find((ep: any) => {
          const eid = (ep.id || '').trim();
          return eid.toLowerCase() === myId.toLowerCase() ||
            clean(eid) === clean(myId) ||
            (myId.toLowerCase().includes('win') && eid.toLowerCase().includes('win')) ||
            (myId.toLowerCase().includes('prod-01') && eid.toLowerCase().includes('prod-01'));
        });
        if (myEp) {
          const isSuppressed = Date.now() < clearCooldownUntilRef.current;
          if (myEp.status === 'under_attack') {
            if (!isSuppressed) {
              setClientShieldStatus('THREAT_DETECTED');
              clientShieldStatusRef.current = 'THREAT_DETECTED';
              if (!clientActiveThreatRef.current) {
                const threat = myEp.active_threat || myEp.incident?.attack_name || 'MALICIOUS ATTACK DETECTED';
                setClientActiveThreat(threat);
                clientActiveThreatRef.current = threat;
              }
            }
          } else if (myEp.status === 'isolated') {
            setClientShieldStatus('ISOLATED');
            clientShieldStatusRef.current = 'ISOLATED';
            setClientActiveThreat('HOST IN NETWORK QUARANTINE');
            clientActiveThreatRef.current = 'HOST IN NETWORK QUARANTINE';
          } else if (myEp.status === 'online') {
            if (!clientActiveThreatRef.current) {
              setClientShieldStatus('SECURE');
              clientShieldStatusRef.current = 'SECURE';
              setClientActiveThreat(null);
            }
          }
        }
      }
    } catch (e) {
      // Backend may be initializing
    }
  };

  useEffect(() => {
    if (isLoggedIn) {
      fetchServerData();
      const interval = setInterval(fetchServerData, 8000);
      return () => clearInterval(interval);
    }
  }, [serverUrl, isLoggedIn]);

  // Local telemetry & attack polling hook (Port 5174 local web server or SOC server)
  useEffect(() => {
    if (!isLoggedIn) return;
    const pollLocalTelemetry = async () => {
      try {
        const isSuppressed = Date.now() < clearCooldownUntilRef.current;
        const activeId = clientNodeIdRef.current || clientNodeId || 'win-prod-01';
        const res = await fetch(`/api/telemetry?client_id=${encodeURIComponent(activeId)}`);
        if (res.ok) {
          const data = await res.json();
          if (data) {
            if (isSuppressed) {
              setClientShieldStatus(prev => prev === 'ISOLATED' ? 'ISOLATED' : 'SECURE');
              setClientActiveThreat(prev => prev === 'HOST IN NETWORK QUARANTINE' ? prev : null);
              if (data.cpu !== undefined) setCpuUsage(Math.min(data.cpu, 24.5));
              if (data.memory !== undefined) setMemoryUsage(Math.min(data.memory, 48.0));
              if (data.network !== undefined) setNetworkLoad(Math.min(data.network, 3.5));
              return;
            }
            if (data.is_attacked && data.active_threat) {
              setClientShieldStatus('THREAT_DETECTED');
              clientShieldStatusRef.current = 'THREAT_DETECTED';
              const threatName = String(data.active_threat).toUpperCase().replace(/_/g, ' ');
              setClientActiveThreat(threatName);
              clientActiveThreatRef.current = threatName;
              if (data.cpu !== undefined) setCpuUsage(data.cpu);
              if (data.memory !== undefined) setMemoryUsage(data.memory);
              if (data.network !== undefined) setNetworkLoad(data.network);
            } else if (!data.is_attacked && !clientActiveThreatRef.current) {
              setClientShieldStatus(prev => prev === 'ISOLATED' ? 'ISOLATED' : 'SECURE');
              clientShieldStatusRef.current = clientShieldStatusRef.current === 'ISOLATED' ? 'ISOLATED' : 'SECURE';
              setClientActiveThreat(prev => prev === 'HOST IN NETWORK QUARANTINE' ? prev : null);
              if (data.cpu !== undefined) setCpuUsage(data.cpu);
              if (data.memory !== undefined) setMemoryUsage(data.memory);
              if (data.network !== undefined) setNetworkLoad(data.network);
            }
          }
        }
      } catch (e) {}
    };
    pollLocalTelemetry();
    const interval = setInterval(pollLocalTelemetry, 1500);
    return () => clearInterval(interval);
  }, [isLoggedIn]);

  // Sniffer Daemon WebSocket Connection (ws://127.0.0.1:9099)
  useEffect(() => {
    if (!isLoggedIn) {
      if (clientWsRef.current) {
        clientWsRef.current.close();
        clientWsRef.current = null;
      }
      setSnifferStatus('disconnected');
      return;
    }

    let reconnectTimer: any;
    const connectSniffer = () => {
      try {
        const ws = new WebSocket('ws://127.0.0.1:9099');
        clientWsRef.current = ws;

        ws.onopen = () => {
          setSnifferStatus('active');
          // Send Client Authentication / Session Start to Sniffer Daemon
          ws.send(JSON.stringify({
            action: 'client_login',
            client_id: clientNodeIdRef.current,
            server_url: serverUrl
          }));
        };

        ws.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            if (!data) return;

            if (data.event === 'sniffer_status') {
              setSnifferStatus(data.is_active ? 'active' : 'standby');
              if (data.shield_status) setClientShieldStatus(data.shield_status);
              if (data.client_id) {
                const normalized = (data.client_id.toLowerCase().startsWith('win-desktop-') || data.client_id.toLowerCase().startsWith('win-laptop-'))
                  ? 'win-prod-01'
                  : data.client_id;
                if (normalized !== clientNodeIdRef.current) {
                  clientNodeIdRef.current = normalized;
                  setClientNodeId(normalized);
                  sessionStorage.setItem('cp_client_node_id', normalized);
                }
              }
              if (data.server_url && (!serverUrl || serverUrl === 'http://127.0.0.1:8000')) {
                setServerUrl(data.server_url);
                localStorage.setItem('cp_server_url', data.server_url);
              }
            } else if (data.event === 'client_telemetry') {
              const isSuppressed = Date.now() < clearCooldownUntilRef.current;
              if (isSuppressed) {
                const sStatus = data.status === 'isolated' ? 'ISOLATED' : 'SECURE';
                setClientShieldStatus(sStatus);
                clientShieldStatusRef.current = sStatus;
                const aThreat = sStatus === 'ISOLATED' ? 'HOST IN NETWORK QUARANTINE' : null;
                setClientActiveThreat(aThreat);
                clientActiveThreatRef.current = aThreat;
                setClientAnomalyScore(0.00031);
                if (data.cpu !== undefined) setCpuUsage(Math.min(data.cpu, 24.5));
                if (data.memory !== undefined) setMemoryUsage(Math.min(data.memory, 48.0));
                if (data.network !== undefined) setNetworkLoad(Math.min(data.network, 3.5));
                return;
              }

              if (data.shield_status === 'THREAT_DETECTED' || data.active_threat) {
                setClientShieldStatus('THREAT_DETECTED');
                clientShieldStatusRef.current = 'THREAT_DETECTED';
                setClientAnomalyScore(data.anomaly_score ?? 0.0482);
                const threatStr = data.active_threat ? String(data.active_threat).toUpperCase().replace(/_/g, ' ') : 'ACTIVE ATTACK';
                setClientActiveThreat(threatStr);
                clientActiveThreatRef.current = threatStr;
                if (data.cpu !== undefined) setCpuUsage(data.cpu);
                if (data.memory !== undefined) setMemoryUsage(data.memory);
                if (data.network !== undefined) setNetworkLoad(data.network);
                if (data.shap_features && data.shap_features.length > 0) {
                  setClientShapFeatures(data.shap_features);
                }
              } else {
                const sStatus = data.shield_status === 'ISOLATED' || data.status === 'isolated' ? 'ISOLATED' : 'SECURE';
                setClientShieldStatus(sStatus);
                clientShieldStatusRef.current = sStatus;
                setClientAnomalyScore(data.anomaly_score ?? 0.00031);
                const aThreat = sStatus === 'ISOLATED' ? 'HOST IN NETWORK QUARANTINE' : null;
                setClientActiveThreat(aThreat);
                clientActiveThreatRef.current = aThreat;
                if (data.cpu !== undefined) setCpuUsage(data.cpu);
                if (data.memory !== undefined) setMemoryUsage(data.memory);
                if (data.network !== undefined) setNetworkLoad(data.network);
                if (data.shap_features && data.shap_features.length > 0) {
                  setClientShapFeatures(data.shap_features);
                }
              }
              if (data.mitigation_message && data.mitigation_message !== dismissedMitigationMessageRef.current) {
                setMitigationAlert({
                  message: data.mitigation_message,
                  timestamp: new Date().toLocaleTimeString()
                });
              }
              setSnifferStatus('active');
            } else if (data.event === 'remote_shutdown') {
              setRemoteShutdownAlert({ countdown: data.countdown || 20, message: data.message || 'Remote Host Shutdown initiated by SOC Master.' });
            } else if (data.event === 'shutdown_aborted') {
              setRemoteShutdownAlert(null);
            } else if (data.event === 'quarantine_status') {
              setClientShieldStatus(data.is_isolated ? 'ISOLATED' : 'SECURE');
              if (data.is_isolated) setClientActiveThreat('HOST IN NETWORK QUARANTINE');
            } else if (data.event === 'client_updated') {
              setUpdateToast({ version: data.version, message: data.message });
              setTimeout(() => setUpdateToast(null), 8000);
            }
          } catch (e) {
            console.error('Sniffer telemetry parse error', e);
          }
        };

        ws.onclose = () => {
          setSnifferStatus('disconnected');
          reconnectTimer = setTimeout(connectSniffer, 3500);
        };

        ws.onerror = () => {
          setSnifferStatus('disconnected');
        };
      } catch (e) {
        setSnifferStatus('disconnected');
      }
    };

    connectSniffer();

    return () => {
      clearTimeout(reconnectTimer);
      if (clientWsRef.current) {
        if (clientWsRef.current.readyState === WebSocket.OPEN) {
          clientWsRef.current.send(JSON.stringify({ action: 'client_logout', client_id: clientNodeIdRef.current }));
        }
        clientWsRef.current.close();
        clientWsRef.current = null;
      }
    };
  }, [isLoggedIn]);

  // Continuous Rest Heartbeat to keep SOC Master endpoints table active & fresh
  useEffect(() => {
    if (!isLoggedIn) return;

    const sendPeriodicHeartbeat = () => {
      const isSuppressed = Date.now() < clearCooldownUntilRef.current;
      const activeId = clientNodeIdRef.current || clientNodeId || 'win-prod-01';
      const isThreat = !isSuppressed && clientShieldStatusRef.current === 'THREAT_DETECTED' && !!clientActiveThreatRef.current;
      const isIsolated = clientShieldStatusRef.current === 'ISOLATED';

      const candidateUrls = [
        localStorage.getItem('cp_server_url'),
        serverUrl,
        'http://10.97.25.2:8000',
        'http://192.168.229.1:8000',
        'http://127.0.0.1:8000'
      ].filter(Boolean) as string[];

      const tried = new Set<string>();
      for (const sUrl of candidateUrls) {
        const clean = sUrl.trim().replace(/\/+$/, '');
        if (tried.has(clean)) continue;
        tried.add(clean);
        fetch(`${clean}/api/fleet/endpoints/heartbeat/${encodeURIComponent(activeId)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: activeId,
            status: isThreat ? 'under_attack' : (isIsolated ? 'isolated' : 'online'),
            cpu: cpuRef.current || 14.2,
            memory: memRef.current || 42.0,
            network: netRef.current || 1.8
          })
        }).catch(() => {});
      }
    };

    sendPeriodicHeartbeat();
    const interval = setInterval(sendPeriodicHeartbeat, 4000);
    return () => clearInterval(interval);
  }, [isLoggedIn, serverUrl]);

  const handleLoginSuccess = (userRole: 'admin' | 'client', node_id?: string) => {
    const id = node_id || 'win-prod-01';
    const savedUrl = localStorage.getItem('cp_server_url');
    if (savedUrl) setServerUrl(savedUrl);
    setIsLoggedIn(true);
    setClientNodeId(id);
    sessionStorage.setItem('cp_client_is_logged_in', 'true');
    sessionStorage.setItem('cp_client_node_id', id);
    setActiveView('client_hud');

    // Send immediate initial heartbeat to Central SOC Master
    const candidateUrls = [
      savedUrl,
      serverUrl,
      'http://10.97.25.2:8000',
      'http://192.168.229.1:8000',
      'http://127.0.0.1:8000'
    ].filter(Boolean) as string[];

    for (const cUrl of candidateUrls) {
      const clean = cUrl.trim().replace(/\/+$/, '');
      fetch(`${clean}/api/fleet/endpoints/heartbeat/${encodeURIComponent(id)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          client_id: id,
          status: 'online',
          cpu: 14.2,
          memory: 42.0,
          network: 1.8
        })
      }).catch(() => {});
    }
  };

  const handleLogout = async () => {
    const activeId = clientNodeIdRef.current || clientNodeId;
    setIsLoggedIn(false);
    sessionStorage.removeItem('cp_client_is_logged_in');
    sessionStorage.removeItem('cp_client_node_id');
    setSnifferStatus('disconnected');

    if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
      try {
        clientWsRef.current.send(JSON.stringify({
          action: 'client_logout',
          client_id: activeId
        }));
      } catch (e) { }
      const wsToClose = clientWsRef.current;
      setTimeout(() => {
        try {
          wsToClose.close();
        } catch (e) { }
      }, 200);
      clientWsRef.current = null;
    }

    const candidateUrls = [
      localStorage.getItem('cp_server_url'),
      serverUrl,
      'http://10.97.25.2:8000',
      'http://192.168.229.1:8000',
      'http://10.97.25.2:8000',
      'http://127.0.0.1:8000'
    ].filter(Boolean) as string[];

    const tried = new Set<string>();
    for (const sUrl of candidateUrls) {
      const clean = sUrl.trim().replace(/\/+$/, '');
      if (tried.has(clean)) continue;
      tried.add(clean);
      try {
        await fetch(`${clean}/api/fleet/endpoints/logout/${encodeURIComponent(activeId)}`, { method: 'POST', keepalive: true });
        break;
      } catch (e) { }
    }

    try {
      await fetch('/api/logout', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: activeId })
      });
    } catch (e) { }
  };

  // Attack profiles with realistic dynamic load & SHAP attribution
  const ATTACK_TELEMETRY: Record<string, { label: string; cpu: number; memory: number; network: number; anomalyScore: number; shap: ShapFeature[] }> = {
    ransomware_blackcat: {
      label: 'ALPHV / BlackCat Ransomware',
      cpu: 88.5,
      memory: 78.4,
      network: 24.6,
      anomalyScore: 0.0482,
      shap: [
        { name: 'handles.nfile', value: 0.52, impact: 'negative' },
        { name: 'handles.nhandles', value: 0.42, impact: 'negative' },
        { name: 'pslist.nproc', value: 0.38, impact: 'positive' },
        { name: 'malfind.protection', value: 0.31, impact: 'negative' },
        { name: 'CPU Load Contribution', value: 0.28, impact: 'negative' }
      ]
    },
    socgholish: {
      label: 'SocGholish (FakeUpdates) Infiltration',
      cpu: 76.5,
      memory: 84.2,
      network: 18.2,
      anomalyScore: 0.0514,
      shap: [
        { name: 'malfind.ninjections', value: 0.48, impact: 'positive' },
        { name: 'pslist.avg_threads', value: 0.44, impact: 'positive' },
        { name: 'ldrmodules.not_in_load', value: 0.38, impact: 'negative' },
        { name: 'modules.nmodules', value: 0.33, impact: 'positive' },
        { name: 'callbacks.ncallbacks', value: 0.22, impact: 'negative' }
      ]
    },
    ddos_synflood: {
      label: 'Volumetric SYN Flood DDoS',
      cpu: 84.0,
      memory: 68.5,
      network: 88.5,
      anomalyScore: 0.0612,
      shap: [
        { name: 'SYN Flag Count', value: 0.62, impact: 'positive' },
        { name: 'Flow Packets/s', value: 0.58, impact: 'negative' },
        { name: 'Flow Bytes/s', value: 0.46, impact: 'negative' },
        { name: 'Fwd Packets Length', value: 0.25, impact: 'positive' },
        { name: 'Flow Duration', value: 0.20, impact: 'positive' }
      ]
    },
    coinminer: {
      label: 'XMRig CryptoMiner Malware',
      cpu: 98.2,
      memory: 76.0,
      network: 14.8,
      anomalyScore: 0.0455,
      shap: [
        { name: 'pslist.nproc', value: 0.55, impact: 'positive' },
        { name: 'CPU Core Utilization', value: 0.52, impact: 'negative' },
        { name: 'handles.nhandles', value: 0.35, impact: 'negative' },
        { name: 'Stratum Traffic', value: 0.28, impact: 'negative' },
        { name: 'malfind.ninjections', value: 0.24, impact: 'positive' }
      ]
    },
    zeroday_anomaly: {
      label: 'Zero-Day Latent Space Anomaly',
      cpu: 86.4,
      memory: 81.2,
      network: 38.0,
      anomalyScore: 0.0145,
      shap: [
        { name: 'Autoencoder Latent Loss', value: 0.65, impact: 'negative' },
        { name: 'Reconstruction Divergence', value: 0.48, impact: 'negative' },
        { name: 'Flow IAT Mean', value: 0.36, impact: 'positive' },
        { name: 'Packet Length Variance', value: 0.28, impact: 'positive' },
        { name: 'Entropy Divergence', value: 0.21, impact: 'negative' }
      ]
    }
  };

  // Client Simulation Triggers
  const handleSimulateAttack = (attackType: string) => {
    // Immediate unsuppress so manual simulation activates with zero latency
    clearCooldownUntilRef.current = 0;

    const activeId = clientNodeIdRef.current || clientNodeId || 'win-prod-01';
    const profile = ATTACK_TELEMETRY[attackType] || {
      label: attackType.toUpperCase().replace(/_/g, ' '),
      cpu: 85.0,
      memory: 78.0,
      network: 22.0,
      anomalyScore: 0.0482,
      shap: [
        { name: 'handles.nhandles', value: 0.42, impact: 'negative' },
        { name: 'pslist.nproc', value: 0.38, impact: 'positive' },
        { name: 'Flow Packets/s', value: 0.29, impact: 'negative' },
        { name: 'SYN Flag Count', value: 0.18, impact: 'positive' },
        { name: 'malfind.ninjections', value: 0.15, impact: 'positive' }
      ]
    };

    setClientActiveThreat(attackType);
    clientActiveThreatRef.current = attackType;
    setClientShieldStatus('THREAT_DETECTED');
    clientShieldStatusRef.current = 'THREAT_DETECTED';
    setCpuUsage(profile.cpu);
    cpuRef.current = profile.cpu;
    setMemoryUsage(profile.memory);
    memRef.current = profile.memory;
    setNetworkLoad(profile.network);
    netRef.current = profile.network;
    setClientAnomalyScore(profile.anomalyScore);
    setClientShapFeatures(profile.shap);

    // 1. Notify local sniffer daemon (ws://127.0.0.1:9099)
    if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
      try {
        clientWsRef.current.send(JSON.stringify({
          action: 'simulate_attack',
          attack_type: attackType,
          client_id: activeId,
          source: 'client_dashboard'
        }));
      } catch (e) {}
    }

    // 2. Notify local client server (port 5174)
    fetch('/api/simulate_attack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ attack_type: attackType, client_id: activeId, source: 'client_dashboard' })
    }).catch(() => {});

    // 3. Dispatch to Central SOC Master across candidate URLs
    const candidates = [
      localStorage.getItem('cp_server_url'),
      serverUrl,
      'http://10.97.25.2:8000',
      'http://192.168.229.1:8000',
      'http://127.0.0.1:8000'
    ].filter(Boolean) as string[];

    const tried = new Set<string>();
    for (const sUrl of candidates) {
      const clean = sUrl.trim().replace(/\/+$/, '');
      if (tried.has(clean)) continue;
      tried.add(clean);
      fetch(`${clean}/api/incidents/report`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          endpoint_id: activeId,
          vector_key: attackType,
          details: `Active simulated threat vector [${profile.label}] injected on host ${activeId}. Neural boundary classification trigger.`,
          anomaly_score: profile.anomalyScore,
          shap_top_features: profile.shap
        })
      }).then(() => {
        fetch(`${clean}/api/fleet/endpoints/heartbeat/${encodeURIComponent(activeId)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: activeId,
            status: 'under_attack',
            cpu: profile.cpu,
            memory: profile.memory,
            network: profile.network
          })
        }).catch(() => {});
      }).catch(() => {});
    }
  };

  const handleClearAttack = async () => {
    const activeId = clientNodeIdRef.current || clientNodeId || 'win-prod-01';

    // 1. Reset suppression lock and clear any lingering mitigation alerts
    clearCooldownUntilRef.current = 0;
    dismissedMitigationMessageRef.current = 'dismissed';
    setMitigationAlert(null);

    // 2. Immediately reset local UI state and refs to clean baseline
    setClientActiveThreat(null);
    clientActiveThreatRef.current = null;
    setClientShieldStatus('SECURE');
    clientShieldStatusRef.current = 'SECURE';
    setCpuUsage(14.2);
    cpuRef.current = 14.2;
    setMemoryUsage(42.0);
    memRef.current = 42.0;
    setNetworkLoad(1.8);
    netRef.current = 1.8;
    setClientAnomalyScore(0.00031);
    setClientShapFeatures([
      { name: 'pslist.nproc', value: 0.12, impact: 'positive' },
      { name: 'handles.nhandles', value: 0.28, impact: 'negative' },
      { name: 'malfind.ninjections', value: 0.05, impact: 'positive' },
      { name: 'Flow Packets/s', value: 0.08, impact: 'negative' },
      { name: 'SYN Flag Count', value: 0.02, impact: 'positive' },
    ]);

    // 3. Notify local sniffer daemon on port 9099
    if (clientWsRef.current && clientWsRef.current.readyState === WebSocket.OPEN) {
      try {
        clientWsRef.current.send(JSON.stringify({ action: 'clear_attack', client_id: activeId, source: 'client_dashboard' }));
      } catch (e) {}
    }

    // 4. Notify local client server on port 5174
    try {
      await fetch('/api/clear_attack', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ client_id: activeId, source: 'client_dashboard' })
      });
    } catch (e) {}

    // 5. Resolve active incidents directly on Central SOC Master
    const candidates = [
      localStorage.getItem('cp_server_url'),
      serverUrl,
      'http://10.97.25.2:8000',
      'http://192.168.229.1:8000',
      'http://127.0.0.1:8000'
    ].filter(Boolean) as string[];

    const tried = new Set<string>();
    for (const sUrl of candidates) {
      const clean = sUrl.trim().replace(/\/+$/, '');
      if (tried.has(clean)) continue;
      tried.add(clean);
      try {
        fetch(`${clean}/api/incidents/resolve-active/${encodeURIComponent(activeId)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ client_id: activeId })
        }).catch(() => {});
        fetch(`${clean}/api/fleet/endpoints/heartbeat/${encodeURIComponent(activeId)}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            client_id: activeId,
            status: 'online',
            clear_active: true,
            cpu: 14.2,
            memory: 42.0,
            network: 1.8
          })
        }).catch(() => {});
      } catch (e) {}
    }
  };

  const handleQueryCopilot = async (prompt: string, customApiKey?: string) => {
    const keyToUse = customApiKey || geminiKey || localStorage.getItem('cp_gemini_key') || '';
    const res = await fetch(`${serverUrl}/api/copilot/query`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, api_key: keyToUse })
    });
    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || 'Failed to query Copilot API');
    }
    return res.json();
  };

  const handleSendMessage = async (msg: { message: string; channel: string }) => {
    await fetch(`${serverUrl}/api/chat/messages`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sender_id: clientNodeId,
        sender_name: `Host Node (${clientNodeId})`,
        sender_role: 'ENDPOINT',
        message: msg.message,
        channel: msg.channel
      })
    });
  };

  if (showSplash) {
    return (
      <SplashScreen
        onComplete={() => {
          sessionStorage.setItem('cp_client_splash_done', 'true');
          setShowSplash(false);
        }}
      />
    );
  }

  if (!isLoggedIn) {
    return (
      <LoginScreen
        portalRole="client"
        serverUrl={serverUrl}
        onLoginSuccess={handleLoginSuccess}
      />
    );
  }

  return (
    <div className="flex flex-col h-screen w-screen bg-slate-950 text-slate-100 overflow-hidden select-none">
      {/* Top Navbar */}
      <Navbar
        currentRole="client"
        activeView={activeView}
        onSelectView={setActiveView}
        onOpenSettings={() => setIsSettingsOpen(true)}
        unreadIncidentsCount={0}
        onLogout={handleLogout}
        themeMode={themeMode}
        isLight={isLight}
        onToggleTheme={toggleLightDark}
      />

      {/* Main Content Body */}
      <main className="flex-1 p-4 overflow-y-auto bg-gradient-to-b from-slate-950 via-slate-900 to-slate-950">
        {/* Active Threat Alert Banner */}
        {clientShieldStatus === 'THREAT_DETECTED' && clientActiveThreat && (
          <div className="mb-4 p-3.5 rounded-xl bg-rose-950/90 border-2 border-rose-500 text-rose-200 flex items-center justify-between shadow-lg shadow-rose-950/70 backdrop-blur-md animate-pulse">
            <div className="flex items-center space-x-3">
              <AlertTriangle className="w-6 h-6 text-rose-400 shrink-0" />
              <div>
                <div className="font-bold text-xs uppercase tracking-wider text-rose-100 flex items-center space-x-2">
                  <span>⚠️ ACTIVE THREAT INTRUSION DETECTED: {clientActiveThreat.toUpperCase()}</span>
                  <span className="text-[10px] text-rose-400 font-mono">[ANOMALY SCORE: {clientAnomalyScore.toFixed(6)}]</span>
                </div>
                <div className="text-xs text-rose-300 font-mono mt-0.5">
                  Malicious signature identified by Deep Neural Engine. Host defense integrity compromised.
                </div>
              </div>
            </div>
            <div className="flex items-center space-x-2">
              <span className="text-[11px] font-mono px-3 py-1 rounded-lg bg-rose-900/80 border border-rose-500/60 text-rose-200 font-bold uppercase tracking-wider">
                ATTACK ACTIVE
              </span>
              <button
                onClick={handleClearAttack}
                className="text-xs font-mono px-3 py-1.5 rounded-lg bg-rose-800/80 hover:bg-rose-700 border border-rose-400 text-white font-bold transition shadow"
              >
                Clear Attack
              </button>
            </div>
          </div>
        )}

        {/* SOAR Playbook Mitigation Alert Banner */}
        {mitigationAlert && (
          <div className="mb-4 p-3.5 rounded-xl bg-emerald-950/90 border border-emerald-500 text-emerald-300 flex items-center justify-between shadow-lg shadow-emerald-950/50 backdrop-blur-md animate-fade-in">
            <div className="flex items-center space-x-3">
              <CheckCircle className="w-5 h-5 text-emerald-400 shrink-0 animate-pulse" />
              <div>
                <div className="font-bold text-xs uppercase tracking-wider text-emerald-100 flex items-center space-x-2">
                  <span>SOAR PLAYBOOK MITIGATION APPLIED</span>
                  <span className="text-[10px] text-emerald-400/80 font-normal">[{mitigationAlert.timestamp}]</span>
                </div>
                <div className="text-xs text-emerald-300 font-mono mt-0.5">{mitigationAlert.message}</div>
              </div>
            </div>
            <button
              onClick={() => {
                dismissedMitigationMessageRef.current = mitigationAlert?.message || 'dismissed';
                setMitigationAlert(null);
              }}
              className="text-emerald-300 hover:text-white text-xs px-3 py-1 rounded-lg bg-emerald-900/60 hover:bg-emerald-800/80 border border-emerald-600/50 transition"
            >
              Dismiss
            </button>
          </div>
        )}

        {/* Enclave Network Quarantine Banner */}
        {clientShieldStatus === 'ISOLATED' && (
          <div className="mb-4 p-3.5 rounded-xl bg-red-950/90 border-2 border-red-500 text-red-200 flex items-center justify-between shadow-lg shadow-red-950/70 backdrop-blur-md animate-pulse">
            <div className="flex items-center space-x-3">
              <ShieldAlert className="w-6 h-6 text-red-400 shrink-0" />
              <div>
                <div className="font-bold text-xs uppercase tracking-wider text-red-100 flex items-center space-x-2">
                  <span>⚠️ HOST ENCLAVE IN NETWORK QUARANTINE</span>
                  <span className="text-[10px] text-red-400 font-normal">[CONTAINMENT DIRECTIVE ACTIVE]</span>
                </div>
                <div className="text-xs text-red-300 font-mono mt-0.5">
                  Host node [{clientNodeId}] has been isolated by Central SOC Master. Lateral network traffic blocked via Windows Firewall.
                </div>
              </div>
            </div>
            <span className="text-[11px] font-mono px-3 py-1 rounded-lg bg-red-900/80 border border-red-500/60 text-red-200 font-bold uppercase tracking-wider">
              ISOLATED
            </span>
          </div>
        )}

        {/* Automated Client Update Notification Toast */}
        {updateToast && (
          <div className="mb-4 p-3.5 rounded-xl bg-cyan-950/90 border border-cyan-400 text-cyan-200 flex items-center justify-between shadow-lg shadow-cyan-950/60 backdrop-blur-md animate-fade-in">
            <div className="flex items-center space-x-3">
              <RefreshCw className="w-5 h-5 text-cyan-400 shrink-0 animate-spin" />
              <div>
                <div className="font-bold text-xs uppercase tracking-wider text-cyan-100 flex items-center space-x-2">
                  <span>AUTOMATED CLIENT UPDATE INSTALLED</span>
                  <span className="text-[10px] text-cyan-400 font-mono">[{updateToast.version}]</span>
                </div>
                <div className="text-xs text-cyan-300 font-mono mt-0.5">
                  {updateToast.message}
                </div>
              </div>
            </div>
            <button
              onClick={() => setUpdateToast(null)}
              className="text-cyan-300 hover:text-white text-xs px-2.5 py-1 rounded bg-cyan-900/60 hover:bg-cyan-800/80 border border-cyan-500/50"
            >
              Dismiss
            </button>
          </div>
        )}

        {activeView === 'client_hud' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 h-full font-mono">
            {/* Left Column: 3D Hologram Shield & Live Telemetry */}
            <div className="space-y-4 flex flex-col justify-between">
              {/* 3D Hologram Status Shield */}
              <HologramShield
                status={clientShieldStatus}
                anomalyScore={clientAnomalyScore}
                activeThreat={clientActiveThreat}
              />

              {/* Real-time Hardware Telemetry Bar */}
              <div className="glass-panel p-4 rounded-xl border border-slate-800 space-y-3">
                <div className="flex items-center justify-between text-xs pb-2 border-b border-slate-800">
                  <div className="flex items-center space-x-2">
                    <span className="text-slate-400">Endpoint ID:</span>
                    <span className="text-white font-bold">{clientNodeId}</span>
                  </div>

                  {/* Sniffer State Indicator */}
                  <span className={`flex items-center space-x-1.5 text-[10px] font-bold px-2 py-0.5 rounded-full border ${snifferStatus === 'active'
                      ? 'bg-emerald-950/80 border-emerald-500/50 text-emerald-400'
                      : snifferStatus === 'standby'
                        ? 'bg-amber-950/80 border-amber-500/50 text-amber-400'
                        : 'bg-rose-950/80 border-rose-500/50 text-rose-400'
                    }`}>
                    <span className={`w-2 h-2 rounded-full ${snifferStatus === 'active' ? 'bg-emerald-400 animate-pulse' : 'bg-rose-400'
                      }`} />
                    <span>
                      {snifferStatus === 'active' ? 'SNIFFER ACTIVE' : snifferStatus === 'standby' ? 'SNIFFER STANDBY' : 'SNIFFER OFFLINE'}
                    </span>
                  </span>
                </div>

                <div className="space-y-2 text-xs">
                  <div>
                    <div className="flex justify-between text-slate-400 text-[11px] mb-1">
                      <span>Memory Load & Handles</span>
                      <span className="text-cyan-400">{memoryUsage.toFixed(1)}%</span>
                    </div>
                    <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden">
                      <div
                        className="bg-cyan-400 h-full transition-all duration-500"
                        style={{ width: `${Math.min(100, memoryUsage)}%` }}
                      />
                    </div>
                  </div>

                  <div>
                    <div className="flex justify-between text-slate-400 text-[11px] mb-1">
                      <span>Network Socket Flow</span>
                      <span className="text-purple-400">{networkLoad.toFixed(2)} MB/s</span>
                    </div>
                    <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden">
                      <div
                        className="bg-purple-400 h-full transition-all duration-500"
                        style={{ width: `${Math.min(100, networkLoad * 20)}%` }}
                      />
                    </div>
                  </div>

                  <div>
                    <div className="flex justify-between text-slate-400 text-[11px] mb-1">
                      <span>CPU Core Utilization</span>
                      <span className="text-emerald-400">{cpuUsage.toFixed(1)}%</span>
                    </div>
                    <div className="w-full bg-slate-800 h-1.5 rounded-full overflow-hidden">
                      <div
                        className="bg-emerald-400 h-full transition-all duration-500"
                        style={{ width: `${Math.min(100, cpuUsage)}%` }}
                      />
                    </div>
                  </div>
                </div>

                <div className="pt-2 border-t border-slate-800 flex items-center justify-between text-[10px] text-slate-400">
                  <span>Daemon: <strong className="text-emerald-400">live_sniffer.py</strong></span>
                  <span>Port: <strong>9099</strong></span>
                </div>
              </div>
            </div>

            {/* Center Column: Real-time PyTorch Gradient SHAP Attribution */}
            <div className="flex flex-col justify-between space-y-4">
              <div className="h-[340px]">
                <ShapAttribution
                  features={clientShapFeatures}
                  isSimulating={!!clientActiveThreat}
                />
              </div>

              <div className="glass-panel p-4 rounded-xl border border-slate-800 text-xs">
                <h4 className="font-bold text-slate-200 uppercase mb-2">Defense Layer Diagnostics</h4>
                <div className="space-y-1 text-slate-400 text-[11px]">
                  <div>• Transformer-BiLSTM Self-Attention Stem: <span className="text-emerald-400">ACTIVE</span></div>
                  <div>• Zero-Day Autoencoder Latent Loss: <span className="text-cyan-400">{clientAnomalyScore.toFixed(6)}</span></div>
                  <div>• Calibrated Threshold $\theta$: <span className="text-amber-400">0.002640</span></div>
                  <div>• Active Host Session: <span className="text-purple-400">Client Authenticated</span></div>
                </div>
              </div>
            </div>

            {/* Right Column: Live Attack Simulation Test Panel */}
            <div className="glass-panel p-5 rounded-xl border border-slate-800 flex flex-col justify-between text-xs">
              <div>
                <div className="flex items-center space-x-2 pb-3 border-b border-slate-800">
                  <Flame className="w-5 h-5 text-rose-500" />
                  <div>
                    <h3 className="font-bold text-white uppercase tracking-wider">
                      LIVE ATTACK SIMULATOR
                    </h3>
                    <p className="text-[10px] text-slate-400">
                      Inject malicious telemetry patterns into local forward passes.
                    </p>
                  </div>
                </div>

                {/* Simulation Buttons */}
                <div className="space-y-2.5 mt-4">
                  {[
                    { id: 'socgholish', label: '1. SocGholish Infiltration', desc: 'Memory thread injection & wscript spike' },
                    { id: 'ransomware_blackcat', label: '2. BlackCat Ransomware', desc: 'Handle file locking & privilege escalation' },
                    { id: 'ddos_synflood', label: '3. Volumetric SYN Flood', desc: 'High-frequency TCP packet burst' },
                    { id: 'coinminer', label: '4. XMRig CryptoMiner', desc: 'High CPU utilization & stratum ports' },
                    { id: 'zeroday_anomaly', label: '5. Zero-Day Unknown Flow', desc: 'Autoencoder reconstruction divergence' },
                  ].map((atk) => (
                    <button
                      key={atk.id}
                      onClick={() => handleSimulateAttack(atk.id)}
                      className={`w-full p-2.5 rounded-lg border text-left transition flex items-center justify-between ${clientActiveThreat === atk.id
                          ? 'bg-rose-950/70 border-rose-500 text-white shadow-lg shadow-rose-500/20'
                          : 'bg-slate-900 border-slate-800 text-slate-300 hover:border-rose-500/40'
                        }`}
                    >
                      <div>
                        <div className="font-bold">{atk.label}</div>
                        <div className="text-[10px] text-slate-400">{atk.desc}</div>
                      </div>
                      <Play className="w-3.5 h-3.5 text-rose-400 shrink-0 ml-2" />
                    </button>
                  ))}
                </div>
              </div>

              {/* Reset Button */}
              <button
                onClick={handleClearAttack}
                className="w-full py-2.5 mt-4 bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 font-bold rounded-lg transition"
              >
                Clear Attack / Restore Normal Telemetry
              </button>
            </div>
          </div>
        )}

        {activeView === 'copilot' && (
          <div className="h-[calc(100vh-100px)]">
            <CopilotModal onQueryCopilot={handleQueryCopilot} />
          </div>
        )}

        {activeView === 'chat' && (
          <div className="h-[calc(100vh-100px)]">
            <ChatHub
              messages={messages}
              currentSenderId={clientNodeId}
              currentSenderName={`Host Node (${clientNodeId})`}
              currentSenderRole="ENDPOINT"
              endpoints={endpoints}
              onSendMessage={handleSendMessage}
            />
          </div>
        )}
      </main>

      {/* Settings Modal */}
      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        serverUrl={serverUrl}
        onSaveServerUrl={(url) => {
          setServerUrl(url);
          localStorage.setItem('cp_server_url', url);
        }}
        currentTheme={themeMode}
        onSaveTheme={(t) => {
          setThemeMode(t as any);
        }}
        currentRole="client"
        currentIdentifier={clientNodeId}
      />

      {/* Remote Host Shutdown Emergency Modal Overlay */}
      {remoteShutdownAlert && (
        <div className="fixed inset-0 z-50 bg-black/95 backdrop-blur-2xl flex items-center justify-center p-6 select-none animate-fade-in">
          <div className="max-w-md w-full bg-red-950/90 border-2 border-red-500 rounded-2xl p-6 shadow-2xl shadow-red-500/50 text-center space-y-5">
            <div className="w-16 h-16 mx-auto rounded-full bg-red-600/20 border-2 border-red-500 flex items-center justify-center animate-bounce">
              <Power className="w-8 h-8 text-red-400" />
            </div>
            
            <div className="space-y-2">
              <div className="inline-block px-3 py-1 rounded-full bg-red-900/80 border border-red-400 text-red-200 text-xs font-bold tracking-widest uppercase">
                EMERGENCY SOC DIRECTIVE
              </div>
              <h2 className="text-xl font-black text-white uppercase tracking-wider">
                Remote Host Shutdown
              </h2>
              <p className="text-xs text-red-200 font-mono">
                {remoteShutdownAlert.message}
              </p>
            </div>

            <div className="p-4 rounded-xl bg-black/60 border border-red-800/80 space-y-1">
              <div className="text-[10px] text-red-400 font-bold uppercase tracking-widest">
                Operating System Termination In:
              </div>
              <div className="text-5xl font-black font-mono text-red-400 animate-pulse">
                {remoteShutdownAlert.countdown}s
              </div>
            </div>

            <div className="pt-2">
              <button
                onClick={handleAbortShutdown}
                className="w-full py-3 px-4 rounded-xl bg-amber-500 hover:bg-amber-400 text-black font-bold uppercase tracking-wider text-xs transition shadow-lg shadow-amber-500/30 flex items-center justify-center space-x-2"
              >
                <AlertTriangle className="w-4 h-4" />
                <span>Abort Shutdown (Admin Override)</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
