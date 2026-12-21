# Bluetooth audio devices that are paired with this laptop: list them, connect one, disconnect one.
# Windows has no plain command for this. The audio driver is asked through Core Audio (IKsControl,
# KSPROPSETID_BtAudio: KSPROPERTY_ONESHOT_RECONNECT / _DISCONNECT), the way Microsoft documents it.
# Run by jarvis/reach/bluetooth.py in its own process. Action and device name come in two environment variables.
# Prints one line of JSON. Changes nothing but the connection of a device that is already paired.
$ErrorActionPreference = "Stop"
$code = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

namespace JarvisBt {
  [StructLayout(LayoutKind.Sequential)] public struct PropertyKey { public Guid fmtid; public uint pid; }
  [StructLayout(LayoutKind.Explicit, Size = 24)] public struct PropVariant { [FieldOffset(0)] public ushort vt; [FieldOffset(8)] public IntPtr p; }
  [StructLayout(LayoutKind.Sequential)] public struct KsProperty { public Guid Set; public uint Id; public uint Flags; }

  [ComImport, Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IMMDeviceEnumerator {
    [PreserveSig] int EnumAudioEndpoints(int dataFlow, uint stateMask, out IMMDeviceCollection devices);
    [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint);
    [PreserveSig] int GetDevice([MarshalAs(UnmanagedType.LPWStr)] string id, out IMMDevice device);
    [PreserveSig] int RegisterEndpointNotificationCallback(IntPtr client);
    [PreserveSig] int UnregisterEndpointNotificationCallback(IntPtr client);
  }
  [ComImport, Guid("0BD7A1BE-7A1A-44DB-8397-CC5392387B5E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IMMDeviceCollection {
    [PreserveSig] int GetCount(out uint count);
    [PreserveSig] int Item(uint index, out IMMDevice device);
  }
  [ComImport, Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IMMDevice {
    [PreserveSig] int Activate(ref Guid iid, uint clsCtx, IntPtr activationParams, [MarshalAs(UnmanagedType.IUnknown)] out object iface);
    [PreserveSig] int OpenPropertyStore(uint access, out IPropertyStore store);
    [PreserveSig] int GetId([MarshalAs(UnmanagedType.LPWStr)] out string id);
    [PreserveSig] int GetState(out uint state);
  }
  [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IPropertyStore {
    [PreserveSig] int GetCount(out uint count);
    [PreserveSig] int GetAt(uint index, out PropertyKey key);
    [PreserveSig] int GetValue(ref PropertyKey key, out PropVariant value);
    [PreserveSig] int SetValue(ref PropertyKey key, ref PropVariant value);
    [PreserveSig] int Commit();
  }
  [ComImport, Guid("2A07407E-6497-4A18-9787-32F79BD0D98F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IDeviceTopology {
    [PreserveSig] int GetConnectorCount(out uint count);
    [PreserveSig] int GetConnector(uint index, out IConnector connector);
    [PreserveSig] int GetSubunitCount(out uint count);
    [PreserveSig] int GetSubunit(uint index, out IntPtr subunit);
    [PreserveSig] int GetPartById(uint id, out IntPtr part);
    [PreserveSig] int GetDeviceId([MarshalAs(UnmanagedType.LPWStr)] out string id);
    [PreserveSig] int GetSignalPath(IntPtr from, IntPtr to, bool rejectMixedPaths, out IntPtr parts);
  }
  [ComImport, Guid("9C2C4058-23F5-41DE-877A-DF3AF236A09E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IConnector {
    [PreserveSig] int GetType(out int type);
    [PreserveSig] int GetDataFlow(out int flow);
    [PreserveSig] int ConnectTo(IConnector to);
    [PreserveSig] int Disconnect();
    [PreserveSig] int IsConnected(out bool connected);
    [PreserveSig] int GetConnectedTo(out IConnector to);
    [PreserveSig] int GetConnectorIdConnectedTo([MarshalAs(UnmanagedType.LPWStr)] out string id);
    [PreserveSig] int GetDeviceIdConnectedTo([MarshalAs(UnmanagedType.LPWStr)] out string id);
  }
  [ComImport, Guid("28F54685-06FD-11D2-B27A-00A0C9223196"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  public interface IKsControl {
    [PreserveSig] int KsProperty(ref KsProperty property, uint propertyLength, IntPtr data, uint dataLength, out uint bytesReturned);
    [PreserveSig] int KsMethod(IntPtr method, uint methodLength, IntPtr data, uint dataLength, out uint bytesReturned);
    [PreserveSig] int KsEvent(IntPtr ev, uint eventLength, IntPtr data, uint dataLength, out uint bytesReturned);
  }
  [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] public class MMDeviceEnumerator { }

  public class Endpoint { public string Name; public string Device; public bool Connected; public string FilterId; }

  public static class Bt {
    [DllImport("ole32.dll")] static extern int PropVariantClear(ref PropVariant pvar);
    static Guid IID_Topology = new Guid("2A07407E-6497-4A18-9787-32F79BD0D98F");
    static Guid IID_KsControl = new Guid("28F54685-06FD-11D2-B27A-00A0C9223196");
    static Guid BtAudio = new Guid("7FA06C40-B8F6-4C7E-8556-E8C33A12E54D");
    static PropertyKey FriendlyName = new PropertyKey { fmtid = new Guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), pid = 14 };
    static PropertyKey DeviceName = new PropertyKey { fmtid = new Guid("026E516E-B814-414B-83CD-856D6FEF4822"), pid = 2 };

    static string Text(IPropertyStore store, PropertyKey key) {
      PropVariant v;
      if (store.GetValue(ref key, out v) != 0) return "";
      string s = (v.vt == 31 && v.p != IntPtr.Zero) ? Marshal.PtrToStringUni(v.p) : "";
      PropVariantClear(ref v);
      return s ?? "";
    }

    public static List<Endpoint> List() {
      var found = new List<Endpoint>();
      var all = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
      IMMDeviceCollection endpoints;
      if (all.EnumAudioEndpoints(2, 1 | 8, out endpoints) != 0) return found;   // render and capture; active or unplugged
      uint count; endpoints.GetCount(out count);
      for (uint i = 0; i < count; i++) {
        try {
          IMMDevice ep; if (endpoints.Item(i, out ep) != 0) continue;
          object topoObj; if (ep.Activate(ref IID_Topology, 23, IntPtr.Zero, out topoObj) != 0) continue;
          IConnector connector; if (((IDeviceTopology)topoObj).GetConnector(0, out connector) != 0) continue;
          string filterId; if (connector.GetDeviceIdConnectedTo(out filterId) != 0 || filterId == null) continue;
          if (filterId.IndexOf("bth", StringComparison.OrdinalIgnoreCase) < 0) continue;   // Bluetooth audio only
          uint state; ep.GetState(out state);
          IPropertyStore store; if (ep.OpenPropertyStore(0, out store) != 0) continue;
          found.Add(new Endpoint { Name = Text(store, FriendlyName), Device = Text(store, DeviceName), Connected = state == 1, FilterId = filterId });
        } catch (Exception) { }
      }
      return found;
    }

    public static int Ask(string filterId, bool connect) {
      var all = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
      IMMDevice filter; int hr = all.GetDevice(filterId, out filter); if (hr != 0) return hr;
      object ksObj; hr = filter.Activate(ref IID_KsControl, 23, IntPtr.Zero, out ksObj); if (hr != 0) return hr;
      var prop = new KsProperty { Set = BtAudio, Id = connect ? 0u : 1u, Flags = 1 };
      uint returned;
      return ((IKsControl)ksObj).KsProperty(ref prop, (uint)Marshal.SizeOf(typeof(KsProperty)), IntPtr.Zero, 0, out returned);
    }

    static string Q(string s) {
      var b = new StringBuilder("\"");
      foreach (char c in (s ?? "")) { if (c == '"' || c == '\\') b.Append('\\'); if (c >= ' ') b.Append(c); }
      return b.Append('"').ToString();
    }

    public static string Run(string action, string name) {
      var eps = List();
      var b = new StringBuilder("{\"ok\":true,\"devices\":[");
      bool first = true; var asked = new List<string>();
      foreach (var e in eps) {
        int hr = 0; bool mine = false;
        if ((action == "connect" || action == "disconnect") && name.Length > 0 && String.Equals(e.Device, name, StringComparison.OrdinalIgnoreCase)) {
          mine = true;
          if (!asked.Contains(e.FilterId)) { asked.Add(e.FilterId); hr = Ask(e.FilterId, action == "connect"); }
        }
        if (!first) b.Append(','); first = false;
        b.Append("{\"device\":" + Q(e.Device) + ",\"name\":" + Q(e.Name) + ",\"connected\":" + (e.Connected ? "true" : "false")
                 + ",\"asked\":" + (mine ? "true" : "false") + ",\"hr\":" + hr + "}");
      }
      return b.Append("]}").ToString();
    }
  }
}
'@
try {
  Add-Type -TypeDefinition $code -Language CSharp
  [Console]::Out.WriteLine([JarvisBt.Bt]::Run("$env:JARVIS_BT_ACTION", "$env:JARVIS_BT_NAME"))
} catch {
  $why = ($_.Exception.Message -replace '[\r\n"\\]', ' ')
  if ($why.Length -gt 400) { $why = $why.Substring(0, 400) }
  [Console]::Out.WriteLine('{"ok":false,"why":"' + $why + '"}')
}
