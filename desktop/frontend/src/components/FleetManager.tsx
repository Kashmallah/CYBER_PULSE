import React, { useState } from 'react';
import { Endpoint } from '../types';
import { Server, ShieldAlert, ShieldCheck, Power, Trash2, Plus, Terminal, RefreshCw, Activity, Cpu, HardDrive, Wifi, Pencil, Eye, EyeOff, Save, Check, Download, ExternalLink, Copy } from 'lucide-react';

interface FleetManagerProps {
  endpoints: Endpoint[];
  onIsolate: (id: string) => Promise<void>;
  onReconnect: (id: string) => Promise<void>;
  onShutdown: (id: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onAddEndpoint: (ep: Partial<Endpoint>) => Promise<void>;
  onEditEndpoint?: (id: string, updates: Partial<Endpoint>) => Promise<void>;
  onPushUpdate?: () => Promise<void>;
  serverUrl?: string;
}

export const FleetManager: React.FC<FleetManagerProps> = ({
  endpoints,
  onIsolate,
  onReconnect,
  onShutdown,
  onDelete,
  onAddEndpoint,
  onEditEndpoint,
  onPushUpdate,
  serverUrl
}) => {
  const [showAddModal, setShowAddModal] = useState(false);
  const [showOnboardingModal, setShowOnboardingModal] = useState(false);
  const [onboardingTab, setOnboardingTab] = useState<'windows' | 'kali' | 'ubuntu'>('windows');
  const [copiedCmd, setCopiedCmd] = useState<string | null>(null);

  const effectiveServerUrl = (serverUrl && !serverUrl.startsWith('file:') && !serverUrl.includes('localhost'))
    ? serverUrl
    : (window.location.protocol.startsWith('http') ? `${window.location.protocol}//${window.location.hostname || '127.0.0.1'}:8000` : 'http://127.0.0.1:8000');

  const copyToClipboard = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedCmd(id);
    setTimeout(() => setCopiedCmd(null), 2000);
  };
  const [newNodeId, setNewNodeId] = useState('');
  const [newHostname, setNewHostname] = useState('');
  const [newPasscode, setNewPasscode] = useState('client123');
  const [newIp, setNewIp] = useState('');
  const [newOs, setNewOs] = useState('Windows 10');
  const [newLocation, setNewLocation] = useState('Finance & Billing Enclave');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [provisioningId, setProvisioningId] = useState<string | null>(null);

  // Edit Host Machine Modal State
  const [showEditModal, setShowEditModal] = useState(false);
  const [editingEp, setEditingEp] = useState<Endpoint | null>(null);
  const [editHostname, setEditHostname] = useState('');
  const [editIp, setEditIp] = useState('');
  const [editOs, setEditOs] = useState('Windows 10');
  const [editLocation, setEditLocation] = useState('');
  const [editPasscode, setEditPasscode] = useState('client123');
  const [editStatus, setEditStatus] = useState<'online' | 'offline' | 'isolated' | 'under_attack'>('online');
  const [editGeoLat, setEditGeoLat] = useState<number>(0);
  const [editGeoLng, setEditGeoLng] = useState<number>(0);
  const [showPasscode, setShowPasscode] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [isEditing, setIsEditing] = useState(false);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newHostname || !newIp) return;
    setAddError(null);
    const id = (newNodeId.trim() || newHostname.toLowerCase().replace(/[^a-z0-9]/g, '-')).toLowerCase();

    setIsSubmitting(true);
    try {
      await onAddEndpoint({
        id,
        hostname: newHostname,
        ip_address: newIp,
        os_type: newOs,
        passcode: newPasscode.trim() || 'client123',
        location_name: newLocation,
        geo_lat: 50.1109,
        geo_lng: 8.6821
      });
      setShowAddModal(false);
      setNewNodeId('');
      setNewHostname('');
      setNewPasscode('client123');
      setNewIp('');
      setAddError(null);
    } catch (err: any) {
      setAddError(err?.message || 'Failed to provision endpoint.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleProvision = async (ep: Endpoint) => {
    setProvisioningId(ep.id);
    // Simulate remote SSH / Paramiko deployment
    await new Promise(r => setTimeout(r, 2000));
    setProvisioningId(null);
  };

  const handleOpenEdit = (ep: Endpoint) => {
    setEditingEp(ep);
    setEditHostname(ep.hostname || '');
    setEditIp(ep.ip_address || '');
    setEditOs(ep.os_type || 'Windows 10');
    setEditLocation(ep.location_name || '');
    setEditPasscode(ep.passcode || 'client123');
    setEditStatus(ep.status || 'offline');
    setEditGeoLat(ep.geo_lat || 0);
    setEditGeoLng(ep.geo_lng || 0);
    setEditError(null);
    setShowPasscode(false);
    setShowEditModal(true);
  };

  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingEp) return;
    if (!editHostname.trim() || !editIp.trim()) {
      setEditError('Hostname and IP Address are required.');
      return;
    }
    setEditError(null);
    setIsEditing(true);
    try {
      if (onEditEndpoint) {
        await onEditEndpoint(editingEp.id, {
          hostname: editHostname.trim(),
          ip_address: editIp.trim(),
          os_type: editOs,
          location_name: editLocation.trim(),
          passcode: editPasscode.trim() || 'client123',
          status: editStatus,
          geo_lat: Number(editGeoLat) || 0,
          geo_lng: Number(editGeoLng) || 0
        });
      }
      setShowEditModal(false);
      setEditingEp(null);
    } catch (err: any) {
      setEditError(err?.message || 'Failed to update endpoint machine configuration.');
    } finally {
      setIsEditing(false);
    }
  };

  return (
    <div className="w-full glass-panel rounded-xl p-5 border border-slate-800">
      {/* Top Controls */}
      <div className="flex items-center justify-between mb-4">
        <div>
          <h2 className="text-base font-semibold font-mono tracking-wider text-slate-100 flex items-center space-x-2">
            <Server className="w-5 h-5 text-cyan-400" />
            <span>SERVER FLEET MANAGEMENT & PROVISIONING</span>
          </h2>
          <p className="text-xs text-slate-400 mt-0.5">
            Orchestrating {endpoints.filter(e => e.status === 'online').length} active ({endpoints.length} total registered) host endpoints across sub-server enclaves.
          </p>
        </div>

        <div className="flex items-center space-x-2">
          <button
            onClick={() => setShowOnboardingModal(true)}
            className="flex items-center space-x-1.5 bg-slate-900 hover:bg-slate-800 border border-cyan-500/50 text-cyan-400 font-semibold text-xs px-3 py-2 rounded-lg transition shadow-md shadow-cyan-950/40"
            title="Download client installer packages or run one-line network setup commands"
          >
            <Download className="w-3.5 h-3.5 text-cyan-400" />
            <span>Install & Onboard Nodes</span>
          </button>

          {onPushUpdate && (
            <button
              onClick={() => onPushUpdate()}
              className="flex items-center space-x-1.5 bg-indigo-950/80 hover:bg-indigo-900 border border-indigo-500/50 text-indigo-300 font-semibold text-xs px-3 py-2 rounded-lg transition shadow-md shadow-indigo-950/50"
              title="Push automated package updates to all connected client nodes"
            >
              <RefreshCw className="w-3.5 h-3.5 text-indigo-400" />
              <span>Broadcast Fleet Update</span>
            </button>
          )}

          <button
            onClick={() => setShowAddModal(true)}
            className="flex items-center space-x-1.5 bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-black font-semibold text-xs px-3.5 py-2 rounded-lg transition shadow-lg shadow-cyan-500/20"
          >
            <Plus className="w-4 h-4" />
            <span>Provision New Host</span>
          </button>
        </div>
      </div>

      {/* Grid of Endpoints */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-2 gap-4">
        {endpoints.map((ep) => {
          const isIsolated = ep.status === 'isolated';
          const isOffline = ep.status === 'offline';

          return (
            <div
              key={ep.id}
              className={`rounded-xl p-4 transition border ${
                isIsolated
                  ? 'glass-panel-danger'
                  : 'bg-slate-900/60 border-slate-800/90 hover:border-cyan-500/40'
              }`}
            >
              {/* Header */}
              <div className="flex items-start justify-between mb-3">
                <div>
                  <div className="flex items-center flex-wrap gap-2">
                    <span className="font-mono font-bold text-sm text-white">{ep.hostname}</span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-cyan-950/70 text-cyan-300 border border-cyan-500/30">
                      ID: {ep.id}
                    </span>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                      {ep.os_type}
                    </span>
                  </div>
                  <div className="text-xs font-mono text-slate-400 mt-1 flex items-center space-x-2">
                    <span>IP: {ep.ip_address}</span>
                    <span>•</span>
                    <span>{ep.location_name}</span>
                  </div>
                </div>

                {/* Status Badge */}
                <div
                  className={`text-[10px] font-mono font-bold uppercase px-2.5 py-1 rounded-full border transition-all duration-300 ${
                    isIsolated
                      ? 'bg-red-950/80 border-red-500 text-red-300 animate-pulse'
                      : ep.status === 'under_attack'
                        ? 'bg-rose-950/90 border-rose-500 text-rose-300 font-extrabold animate-pulse shadow-lg shadow-rose-950/80 ring-1 ring-rose-500'
                        : isOffline
                          ? 'bg-slate-900 border-slate-700 text-slate-400'
                          : 'bg-emerald-950/80 border-emerald-500/60 text-emerald-300'
                  }`}
                >
                  {ep.status === 'under_attack' ? 'UNDER ATTACK' : ep.status}
                </div>
              </div>

              {/* Resource Gauges */}
              <div className="grid grid-cols-3 gap-2 my-3 p-2 rounded-lg bg-slate-950/60 border border-slate-800/80 text-xs font-mono">
                <div className="flex flex-col items-center">
                  <div className="flex items-center space-x-1 text-slate-400 text-[10px] mb-1">
                    <Cpu className="w-3 h-3 text-cyan-400" />
                    <span>CPU</span>
                  </div>
                  <span className="font-bold text-white">{ep.cpu_usage || 0}%</span>
                </div>
                <div className="flex flex-col items-center">
                  <div className="flex items-center space-x-1 text-slate-400 text-[10px] mb-1">
                    <HardDrive className="w-3 h-3 text-purple-400" />
                    <span>RAM</span>
                  </div>
                  <span className="font-bold text-white">{ep.memory_usage || 0}%</span>
                </div>
                <div className="flex flex-col items-center">
                  <div className="flex items-center space-x-1 text-slate-400 text-[10px] mb-1">
                    <Wifi className="w-3 h-3 text-emerald-400" />
                    <span>NET</span>
                  </div>
                  <span className="font-bold text-white">{ep.network_load || 0} MB/s</span>
                </div>
              </div>

              {/* Action Buttons */}
              <div className="flex items-center justify-between pt-2 border-t border-slate-800/80 text-xs">
                {/* Quarantine / Isolate Toggle */}
                {isIsolated ? (
                  <button
                    onClick={() => onReconnect(ep.id)}
                    className="flex items-center space-x-1 px-3 py-1.5 rounded-lg bg-emerald-950 border border-emerald-500/60 text-emerald-300 hover:bg-emerald-900 transition font-mono"
                  >
                    <ShieldCheck className="w-3.5 h-3.5" />
                    <span>Restore LAN</span>
                  </button>
                ) : (
                  <button
                    onClick={() => onIsolate(ep.id)}
                    className="flex items-center space-x-1 px-3 py-1.5 rounded-lg bg-red-950/80 border border-red-500/60 text-red-300 hover:bg-red-900 transition font-mono"
                  >
                    <ShieldAlert className="w-3.5 h-3.5" />
                    <span>Isolate Node</span>
                  </button>
                )}

                {/* Host Controls */}
                <div className="flex items-center space-x-1.5">
                  {/* Edit Host Button */}
                  <button
                    onClick={() => handleOpenEdit(ep)}
                    className="flex items-center space-x-1 px-2.5 py-1.5 rounded-lg bg-cyan-950/80 hover:bg-cyan-900 border border-cyan-500/50 text-cyan-300 hover:text-cyan-200 transition font-mono text-[11px] shadow-sm shadow-cyan-950/50"
                    title="Edit Client Machine Configuration"
                  >
                    <Pencil className="w-3 h-3 text-cyan-400" />
                    <span>Edit</span>
                  </button>

                  {/* Remote Provision Script Button */}
                  <button
                    onClick={() => handleProvision(ep)}
                    disabled={provisioningId === ep.id}
                    className="flex items-center space-x-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 transition font-mono text-[11px]"
                    title="SSH / Paramiko Remote Sniffer Daemon Push"
                  >
                    <Terminal className="w-3 h-3 text-cyan-400" />
                    <span>{provisioningId === ep.id ? 'Pushing...' : 'Provision SSH'}</span>
                  </button>
                </div>

                {/* Shutdown & Delete */}
                <div className="flex items-center space-x-1">
                  <button
                    onClick={() => onShutdown(ep.id)}
                    className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-amber-950 text-slate-400 hover:text-amber-400 transition"
                    title="Remote Host Shutdown"
                  >
                    <Power className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => onDelete(ep.id)}
                    className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-red-950 text-slate-400 hover:text-red-400 transition"
                    title="Deregister Endpoint"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Add Endpoint Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700 rounded-xl max-w-md w-full p-6 shadow-2xl">
            <h3 className="text-base font-bold font-mono text-white mb-4 flex items-center space-x-2">
              <Plus className="w-5 h-5 text-cyan-400" />
              <span>PROVISION NEW HOST NODE</span>
            </h3>

            <form onSubmit={handleAdd} className="space-y-3 font-mono text-xs">
              {addError && (
                <div className="p-2.5 rounded-lg bg-rose-950/80 border border-rose-500/60 text-rose-300 text-[11px]">
                  {addError}
                </div>
              )}
              <div>
                <label className="block text-slate-400 mb-1">Hostname</label>
                <input
                  type="text"
                  required
                  placeholder="e.g. WIN10-FINANCE-02"
                  value={newHostname}
                  onChange={(e) => {
                    setNewHostname(e.target.value);
                    if (!newNodeId) {
                      setNewNodeId(e.target.value.toLowerCase().replace(/[^a-z0-9]/g, '-'));
                    }
                  }}
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">Client Node ID (Username)</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. win-desktop-02"
                    value={newNodeId}
                    onChange={(e) => setNewNodeId(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-purple-400 font-mono"
                  />
                </div>

                <div>
                  <label className="block text-slate-400 mb-1">Initial Passcode (Password)</label>
                  <input
                    type="text"
                    required
                    placeholder="e.g. client123"
                    value={newPasscode}
                    onChange={(e) => setNewPasscode(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-purple-400 font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block text-slate-400 mb-1">IP Address / Subnet</label>
                <input
                  type="text"
                  required
                  placeholder="192.168.1.xxx"
                  value={newIp}
                  onChange={(e) => setNewIp(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                />
              </div>

              <div>
                <label className="block text-slate-400 mb-1">Operating System</label>
                <select
                  value={newOs}
                  onChange={(e) => setNewOs(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                >
                  <option value="Windows 10">Windows 10 / 11</option>
                  <option value="Kali Linux">Kali Linux</option>
                  <option value="Ubuntu 22.04">Ubuntu 22.04 LTS</option>
                  <option value="RHEL Server">Red Hat Enterprise Linux</option>
                </select>
              </div>

              <div>
                <label className="block text-slate-400 mb-1">Enterprise Department / Enclave Zone</label>
                <input
                  type="text"
                  list="department-suggestions"
                  value={newLocation}
                  onChange={(e) => setNewLocation(e.target.value)}
                  placeholder="e.g. Finance & Billing Enclave"
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                />
                <datalist id="department-suggestions">
                  <option value="Finance & Billing Enclave" />
                  <option value="SecOps & Threat Intel Core" />
                  <option value="DevOps & Cloud Cluster" />
                  <option value="R&D Neural Computing Lab" />
                  <option value="Executive Command (HQ)" />
                  <option value="Core Datacenter & Infrastructure" />
                  <option value="Customer Operations & CRM" />
                  <option value="HR & Legal Compliance" />
                </datalist>
              </div>

              <div className="flex items-center justify-end space-x-3 pt-4 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setShowAddModal(false)}
                  className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-black font-bold flex items-center space-x-1"
                >
                  {isSubmitting ? <RefreshCw className="w-4 h-4 animate-spin" /> : <span>Deploy Host</span>}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Edit Endpoint Modal */}
      {showEditModal && editingEp && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-cyan-500/50 rounded-xl max-w-lg w-full p-6 shadow-2xl overflow-y-auto max-h-[90vh]">
            <div className="flex items-center justify-between pb-3 mb-4 border-b border-slate-800">
              <h3 className="text-base font-bold font-mono text-white flex items-center space-x-2">
                <Pencil className="w-5 h-5 text-cyan-400" />
                <span>EDIT HOST CONFIGURATION</span>
              </h3>
              <span className="text-xs font-mono px-2 py-0.5 rounded bg-cyan-950 text-cyan-300 border border-cyan-500/30">
                ID: {editingEp.id}
              </span>
            </div>

            <form onSubmit={handleSaveEdit} className="space-y-3 font-mono text-xs">
              {editError && (
                <div className="p-2.5 rounded-lg bg-rose-950/80 border border-rose-500/60 text-rose-300 text-[11px]">
                  {editError}
                </div>
              )}

              <div>
                <label className="block text-slate-400 mb-1">Hostname</label>
                <input
                  type="text"
                  required
                  value={editHostname}
                  onChange={(e) => setEditHostname(e.target.value)}
                  placeholder="e.g. WindowsDesktop-1 or WIN10-FINANCE-01"
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">IP Address / Subnet</label>
                  <input
                    type="text"
                    required
                    value={editIp}
                    onChange={(e) => setEditIp(e.target.value)}
                    placeholder="192.168.1.xxx"
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                  />
                </div>

                <div>
                  <label className="block text-slate-400 mb-1">Operating System</label>
                  <select
                    value={editOs}
                    onChange={(e) => setEditOs(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                  >
                    <option value="Windows 10">Windows 10</option>
                    <option value="Windows 11 Enterprise">Windows 11 Enterprise</option>
                    <option value="Kali Linux">Kali Linux</option>
                    <option value="Ubuntu 22.04">Ubuntu 22.04 LTS</option>
                    <option value="RHEL Server">Red Hat Enterprise Linux</option>
                    <option value="macOS Sonoma">macOS Sonoma / Ventura</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block text-slate-400 mb-1">Enterprise Department / Enclave Zone</label>
                <input
                  type="text"
                  list="edit-department-suggestions"
                  value={editLocation}
                  onChange={(e) => setEditLocation(e.target.value)}
                  placeholder="e.g. Finance & Billing Enclave"
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                />
                <datalist id="edit-department-suggestions">
                  <option value="Finance & Billing Enclave" />
                  <option value="SecOps & Threat Intel Core" />
                  <option value="DevOps & Cloud Cluster" />
                  <option value="R&D Neural Computing Lab" />
                  <option value="Executive Command (HQ)" />
                  <option value="Core Datacenter & Infrastructure" />
                  <option value="Customer Operations & CRM" />
                  <option value="HR & Legal Compliance" />
                </datalist>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">Enclave Passcode</label>
                  <div className="relative">
                    <input
                      type={showPasscode ? "text" : "password"}
                      value={editPasscode}
                      onChange={(e) => setEditPasscode(e.target.value)}
                      placeholder="client123"
                      className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400 pr-9 font-mono"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPasscode(!showPasscode)}
                      className="absolute right-2.5 top-2.5 text-slate-400 hover:text-white"
                    >
                      {showPasscode ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <div>
                  <label className="block text-slate-400 mb-1">Node Posture / Status</label>
                  <select
                    value={editStatus}
                    onChange={(e) => setEditStatus(e.target.value as any)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                  >
                    <option value="online">Online (Active)</option>
                    <option value="offline">Offline (Standby)</option>
                    <option value="isolated">Isolated (Network Quarantine)</option>
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">Geo Latitude</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={editGeoLat}
                    onChange={(e) => setEditGeoLat(parseFloat(e.target.value) || 0)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                  />
                </div>

                <div>
                  <label className="block text-slate-400 mb-1">Geo Longitude</label>
                  <input
                    type="number"
                    step="0.0001"
                    value={editGeoLng}
                    onChange={(e) => setEditGeoLng(parseFloat(e.target.value) || 0)}
                    className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-cyan-400"
                  />
                </div>
              </div>

              <div className="flex items-center justify-end space-x-3 pt-4 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => {
                    setShowEditModal(false);
                    setEditingEp(null);
                  }}
                  className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isEditing}
                  className="px-4 py-2 rounded-lg bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-black font-bold flex items-center space-x-1.5 shadow-lg shadow-cyan-500/20"
                >
                  {isEditing ? <RefreshCw className="w-4 h-4 animate-spin" /> : (
                    <>
                      <Save className="w-4 h-4" />
                      <span>Save Changes</span>
                    </>
                  )}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Client Enclave Installation & Onboarding Modal */}
      {showOnboardingModal && (
        <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-md flex items-center justify-center p-4">
          <div className="bg-slate-900 border border-slate-700/80 rounded-2xl max-w-2xl w-full p-6 shadow-2xl font-mono text-xs space-y-4">
            <div className="flex items-center justify-between pb-3 border-b border-slate-800">
              <div className="flex items-center space-x-2">
                <Download className="w-5 h-5 text-cyan-400" />
                <h3 className="text-sm font-bold text-white uppercase tracking-wider">
                  CLIENT ENCLAVE INSTALLATION & ONBOARDING
                </h3>
              </div>
              <button
                onClick={() => setShowOnboardingModal(false)}
                className="p-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-white"
              >
                ✕
              </button>
            </div>

            <p className="text-slate-400 text-[11px]">
              Deploy the autonomous CYBER PULSE defense agent onto target virtual machines or physical endpoints. Select the host operating system below for instant 1-line installation or standalone binaries.
            </p>

            {/* OS Selection Tabs */}
            <div className="flex border-b border-slate-800 space-x-2">
              <button
                onClick={() => setOnboardingTab('windows')}
                className={`px-4 py-2 text-xs font-bold transition border-b-2 ${
                  onboardingTab === 'windows'
                    ? 'border-cyan-400 text-cyan-400'
                    : 'border-transparent text-slate-400 hover:text-white'
                }`}
              >
                Windows 10 / 11
              </button>
              <button
                onClick={() => setOnboardingTab('kali')}
                className={`px-4 py-2 text-xs font-bold transition border-b-2 ${
                  onboardingTab === 'kali'
                    ? 'border-cyan-400 text-cyan-400'
                    : 'border-transparent text-slate-400 hover:text-white'
                }`}
              >
                Kali Linux
              </button>
              <button
                onClick={() => setOnboardingTab('ubuntu')}
                className={`px-4 py-2 text-xs font-bold transition border-b-2 ${
                  onboardingTab === 'ubuntu'
                    ? 'border-cyan-400 text-cyan-400'
                    : 'border-transparent text-slate-400 hover:text-white'
                }`}
              >
                Ubuntu Linux (22.04 / 24.04)
              </button>
            </div>

            {/* TAB CONTENT: Windows */}
            {onboardingTab === 'windows' && (
              <div className="space-y-3 pt-2">
                <div>
                  <div className="flex items-center justify-between text-slate-300 font-bold mb-1 text-[11px]">
                    <span>1. Automated One-Line Setup (PowerShell Admin):</span>
                    <button
                      onClick={() => copyToClipboard(`irm ${effectiveServerUrl}/install.ps1 | iex`, 'win-ps')}
                      className="text-cyan-400 hover:text-cyan-300 text-[10px] flex items-center space-x-1"
                    >
                      {copiedCmd === 'win-ps' ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      <span>{copiedCmd === 'win-ps' ? 'COPIED!' : 'COPY COMMAND'}</span>
                    </button>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800 text-cyan-300 select-all font-mono text-[11px] break-all">
                    irm {effectiveServerUrl}/install.ps1 | iex
                  </div>
                </div>

                <div className="pt-2 border-t border-slate-800/80 space-y-2">
                  <span className="text-slate-300 font-bold text-[11px]">2. Standalone Package Downloads:</span>
                  <div className="grid grid-cols-2 gap-2">
                    <a
                      href={`${effectiveServerUrl}/download/CyberPulse_Client_Setup.exe`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="p-2.5 rounded-lg bg-cyan-950/50 hover:bg-cyan-950 border border-cyan-500/40 text-cyan-300 flex items-center justify-between transition"
                    >
                      <div>
                        <div className="font-bold text-[11px]">Setup Executable (.exe)</div>
                        <div className="text-[9px] text-slate-400">Windows Installer (14 MB)</div>
                      </div>
                      <Download className="w-4 h-4 text-cyan-400" />
                    </a>
                    <a
                      href={`${effectiveServerUrl}/download/client_enclave.zip`}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="p-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-800 border border-slate-700 text-slate-200 flex items-center justify-between transition"
                    >
                      <div>
                        <div className="font-bold text-[11px]">Client Enclave Archive (.zip)</div>
                        <div className="text-[9px] text-slate-400">Models & Scripts (5 MB)</div>
                      </div>
                      <Download className="w-4 h-4 text-slate-400" />
                    </a>
                  </div>
                </div>

                <div className="p-2 rounded-lg bg-slate-950/70 border border-slate-800 text-[10px] text-slate-400 space-y-0.5">
                  <div>• Default Client Login: <strong className="text-white">win-prod-01</strong> | Passcode: <strong className="text-white">client123</strong></div>
                  <div>• Creates desktop shortcut: <strong>CYBER PULSE Client Dashboard</strong></div>
                  <div>• Connects automatically to SOC Master at <strong className="text-cyan-400">{effectiveServerUrl}</strong></div>
                </div>
              </div>
            )}

            {/* TAB CONTENT: Kali Linux */}
            {onboardingTab === 'kali' && (
              <div className="space-y-3 pt-2">
                <div>
                  <div className="flex items-center justify-between text-slate-300 font-bold mb-1 text-[11px]">
                    <span>1. Automated One-Line Setup (Terminal):</span>
                    <button
                      onClick={() => copyToClipboard(`curl -sSL ${effectiveServerUrl}/install.sh | bash`, 'kali-curl')}
                      className="text-cyan-400 hover:text-cyan-300 text-[10px] flex items-center space-x-1"
                    >
                      {copiedCmd === 'kali-curl' ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      <span>{copiedCmd === 'kali-curl' ? 'COPIED!' : 'COPY COMMAND'}</span>
                    </button>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800 text-cyan-300 select-all font-mono text-[11px] break-all">
                    curl -sSL {effectiveServerUrl}/install.sh | bash
                  </div>
                </div>

                <div className="pt-2 border-t border-slate-800/80 space-y-2">
                  <span className="text-slate-300 font-bold text-[11px]">2. Manual Archive Download:</span>
                  <a
                    href={`${effectiveServerUrl}/download/client_enclave.zip`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-800 border border-slate-700 text-slate-200 flex items-center justify-between transition"
                  >
                    <div>
                      <div className="font-bold text-[11px]">client_enclave.zip</div>
                      <div className="text-[9px] text-slate-400">Extract and run: bash start_client.sh kali-sec-01 kali</div>
                    </div>
                    <Download className="w-4 h-4 text-cyan-400" />
                  </a>
                </div>

                <div className="p-2 rounded-lg bg-slate-950/70 border border-slate-800 text-[10px] text-slate-400 space-y-0.5">
                  <div>• Default Node ID: <strong className="text-white">kali-sec-01</strong> | Passcode: <strong className="text-white">client123</strong></div>
                  <div>• Automatically creates Python 3 virtual environment and PyTorch CPU inference engine.</div>
                  <div>• Creates application launcher: <strong>~/.cyberpulse/client_enclave/start_client.sh</strong></div>
                </div>
              </div>
            )}

            {/* TAB CONTENT: Ubuntu Linux */}
            {onboardingTab === 'ubuntu' && (
              <div className="space-y-3 pt-2">
                <div>
                  <div className="flex items-center justify-between text-slate-300 font-bold mb-1 text-[11px]">
                    <span>1. Automated One-Line Setup (Terminal):</span>
                    <button
                      onClick={() => copyToClipboard(`curl -sSL ${effectiveServerUrl}/install.sh | bash`, 'ubu-curl')}
                      className="text-cyan-400 hover:text-cyan-300 text-[10px] flex items-center space-x-1"
                    >
                      {copiedCmd === 'ubu-curl' ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      <span>{copiedCmd === 'ubu-curl' ? 'COPIED!' : 'COPY COMMAND'}</span>
                    </button>
                  </div>
                  <div className="p-2.5 rounded-lg bg-slate-950 border border-slate-800 text-cyan-300 select-all font-mono text-[11px] break-all">
                    curl -sSL {effectiveServerUrl}/install.sh | bash
                  </div>
                </div>

                <div className="pt-2 border-t border-slate-800/80 space-y-2">
                  <span className="text-slate-300 font-bold text-[11px]">2. Manual Archive Download:</span>
                  <a
                    href={`${effectiveServerUrl}/download/client_enclave.zip`}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="p-2.5 rounded-lg bg-slate-800/80 hover:bg-slate-800 border border-slate-700 text-slate-200 flex items-center justify-between transition"
                  >
                    <div>
                      <div className="font-bold text-[11px]">client_enclave.zip</div>
                      <div className="text-[9px] text-slate-400">Extract and run: bash start_client.sh ubuntu-srv-01 ubuntu</div>
                    </div>
                    <Download className="w-4 h-4 text-cyan-400" />
                  </a>
                </div>

                <div className="p-2 rounded-lg bg-slate-950/70 border border-slate-800 text-[10px] text-slate-400 space-y-0.5">
                  <div>• Default Node ID: <strong className="text-white">ubuntu-srv-01</strong> | Passcode: <strong className="text-white">client123</strong></div>
                  <div>• Provisions Python virtual environment and sets up local HUD on port 5174.</div>
                </div>
              </div>
            )}

            <div className="flex items-center justify-between pt-3 border-t border-slate-800 text-xs">
              <a
                href={`${effectiveServerUrl}/install`}
                target="_blank"
                rel="noopener noreferrer"
                className="text-cyan-400 hover:underline flex items-center space-x-1 text-[11px]"
              >
                <span>Open Dedicated Onboarding Page (/install)</span>
                <ExternalLink className="w-3 h-3" />
              </a>

              <button
                onClick={() => setShowOnboardingModal(false)}
                className="px-4 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 font-semibold"
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
