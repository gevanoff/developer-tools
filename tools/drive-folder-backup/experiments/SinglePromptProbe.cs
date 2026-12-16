// Disposable proof only. Not packaged with Drive Folder Backup.
using System;
using System.IO;
using System.Runtime.InteropServices;
using DISPPARAMS = System.Runtime.InteropServices.ComTypes.DISPPARAMS;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;

internal static class SinglePromptProbe
{
    const int ValidateOnly = 1, Create = 2, Disable = 8, PasswordLogon = 1;
    const int Cancelled = 1223;
    const uint PromptFlags = 0x2 | 0x80 | 0x40000 | 0x100000;
    const int PasswordChars = 257; // CREDUI_MAX_PASSWORD_LENGTH + terminating NUL.

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct CredUiInfo {
        public int Size;
        public IntPtr Parent;
        public string Message, Caption;
        public IntPtr Banner;
    }

    [DllImport("credui.dll", EntryPoint = "CredUIPromptForCredentialsW", ExactSpelling = true,
        CharSet = CharSet.Unicode)]
    static extern int Prompt(ref CredUiInfo info, string target, IntPtr reserved, int error,
        StringBuilder user, int userChars, IntPtr password, int passwordChars,
        [MarshalAs(UnmanagedType.Bool)] ref bool save, uint flags);

    [DllImport("oleaut32.dll", ExactSpelling = true)]
    static extern IntPtr SysAllocString(IntPtr value);
    [DllImport("oleaut32.dll", ExactSpelling = true)]
    static extern uint SysStringLen(IntPtr value);
    [DllImport("oleaut32.dll", ExactSpelling = true)]
    static extern int VariantClear(IntPtr variant);

    [ComImport, Guid("00020400-0000-0000-C000-000000000046"),
        InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface NativeDispatch {
        [PreserveSig] int GetTypeInfoCount(out uint count);
        [PreserveSig] int GetTypeInfo(uint i, uint lcid, out IntPtr info);
        [PreserveSig] int GetIDsOfNames(ref Guid iid,
            [MarshalAs(UnmanagedType.LPArray, ArraySubType = UnmanagedType.LPWStr)] string[] names,
            uint count, uint lcid, out int id);
        [PreserveSig] int Invoke(int id, ref Guid iid, uint lcid, ushort flags,
            ref DISPPARAMS args, IntPtr result, IntPtr exceptionInfo, IntPtr argError);
    }

    static void Clear(IntPtr ptr, int chars) {
        for (int i = 0; i < chars; ++i) Marshal.WriteInt16(ptr, i * 2, 0);
    }

    // RegisterTask through IDispatch. Only the native password BSTR reaches COM. The
    // main process cannot read it via stdout, a file, environment, or arguments.
    static int Register(object folder, string name, string xml, string user, IntPtr password, int flags) {
        NativeDispatch dispatch = (NativeDispatch)folder;
        Guid iid = Guid.Empty;
        int id;
        int hr = dispatch.GetIDsOfNames(ref iid, new[] {"RegisterTask"}, 1, 0x0400, out id);
        if (hr < 0) return hr;
        int size = IntPtr.Size == 8 ? 24 : 16;
        IntPtr variants = Marshal.AllocCoTaskMem(7 * size);
        IntPtr passwordBstr = IntPtr.Zero;
        for (int i = 0; i < 7 * size; ++i) Marshal.WriteByte(variants, i, 0);
        try {
            object[] reversed = { null, PasswordLogon, null, user, flags, xml, name };
            for (int i = 0; i < reversed.Length; ++i)
                if (i != 2) Marshal.GetNativeVariantForObject(reversed[i], IntPtr.Add(variants, i * size));
            if (password != IntPtr.Zero) {
                passwordBstr = SysAllocString(password);
                if (passwordBstr == IntPtr.Zero) return unchecked((int)0x8007000E);
                Marshal.WriteInt16(variants, 2 * size, 8);  // VT_BSTR
                Marshal.WriteIntPtr(variants, 2 * size + 8, passwordBstr);
            }
            var p = new DISPPARAMS { rgvarg = variants, cArgs = 7 };
            return dispatch.Invoke(id, ref iid, 0x0400, 1, ref p, IntPtr.Zero, IntPtr.Zero, IntPtr.Zero);
        } finally {
            if (passwordBstr != IntPtr.Zero) Clear(passwordBstr, checked((int)SysStringLen(passwordBstr)));
            for (int i = 0; i < 7; ++i) VariantClear(IntPtr.Add(variants, i * size));
            Marshal.FreeCoTaskMem(variants);
        }
    }

    static string ReadFixture(string path, WindowsIdentity identity) {
        var fi = new FileInfo(path);
        if (!fi.Exists || fi.Length == 0 || fi.Length > 65536)
            throw new InvalidDataException();
        var doc = new XmlDocument { XmlResolver = null };
        using (var reader = XmlReader.Create(fi.FullName, new XmlReaderSettings {
            DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null, MaxCharactersInDocument = 65536
        })) doc.Load(reader);
        var ns = new XmlNamespaceManager(doc.NameTable);
        ns.AddNamespace("t", "http://schemas.microsoft.com/windows/2004/02/mit/task");
        Func<string, string> val = q => {
            XmlNode node = doc.SelectSingleNode(q, ns);
            return node == null ? "" : node.InnerText;
        };
        const string root = "/t:Task/";
        const string pr = root + "t:Principals/t:Principal/";
        const string act = root + "t:Actions/t:Exec/";
        const string trg = root + "t:Triggers/t:CalendarTrigger/";
        if (doc.SelectNodes(root + "t:Actions/*", ns).Count != 1 ||
            doc.SelectNodes(root + "t:Triggers/*", ns).Count != 1 ||
            doc.SelectNodes(root + "t:Principals/*", ns).Count != 1 ||
            val(pr + "t:UserId") != identity.User.Value ||
            val(pr + "t:LogonType") != "Password" ||
            val(pr + "t:RunLevel") != "LeastPrivilege" ||
            val(root + "t:Settings/t:Enabled") != "false" ||
            val(trg + "t:ScheduleByDay/t:DaysInterval") != "1" ||
            !Regex.IsMatch(val(trg + "t:StartBoundary"), @"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$") ||
            !val(act + "t:Command").EndsWith(@"\rclone.exe", StringComparison.OrdinalIgnoreCase) ||
            !val(act + "t:Arguments").Contains("SingleFlowDisposableProbe"))
            throw new InvalidDataException();
        return doc.OuterXml;
    }

    [STAThread]
    static int Main(string[] args) {
        const string namePattern = @"\ADriveFolderBackup-single-flow-[0-9a-f]{16}\z";
        if (args.Length != 3 || (args[0] != "--validate" && args[0] != "--register-disabled")
            || !Regex.IsMatch(args[1], namePattern)) return 2;
        try {
            using (var identity = WindowsIdentity.GetCurrent()) {
                string xml = ReadFixture(args[2], identity);
                dynamic service = Activator.CreateInstance(Type.GetTypeFromProgID("Schedule.Service", true));
                service.Connect();
                dynamic folder = service.GetFolder("\\");
                // TASK_VALIDATE_ONLY never creates a task and takes no password.
                int validation = Register((object)folder, args[1], xml, null, IntPtr.Zero, ValidateOnly);
                if (args[0] == "--validate" || validation < 0) return validation;

                // Reject automated/noninteractive invocation prior to any prompt.
                if (!Environment.UserInteractive || Console.IsInputRedirected && Console.IsOutputRedirected)
                    return 3;
                foreach (dynamic task in folder.GetTasks(1))
                    if (String.Equals((string)task.Name, args[1], StringComparison.OrdinalIgnoreCase))
                        return 4;
                IntPtr password = Marshal.AllocCoTaskMem(PasswordChars * 2);
                Clear(password, PasswordChars);
                try {
                    var user = new StringBuilder(identity.Name, 514);
                    var info = new CredUiInfo {
                        Size = Marshal.SizeOf(typeof(CredUiInfo)),
                        Caption = "Drive Folder Backup test setup",
                        Message = "Authorize only the disposable, disabled backup task for this Windows account."
                    };
                    bool save = false;
                    int rc = Prompt(ref info, "Drive Folder Backup disposable task", IntPtr.Zero, 0,
                        user, user.Capacity, password, PasswordChars, ref save, PromptFlags);
                    if (rc == Cancelled) return Cancelled;
                    if (rc != 0) return rc;
                    if (!String.Equals(identity.Name, user.ToString(), StringComparison.OrdinalIgnoreCase)
                        || Marshal.ReadInt16(password) == 0) return 5;
                    int result = Register((object)folder, args[1], xml, identity.Name, password, Create | Disable);
                    return result < 0 ? result : 0;
                } finally {
                    Clear(password, PasswordChars);
                    Marshal.FreeCoTaskMem(password);
                }
            }
        } catch (InvalidDataException) {
            return 6;
        } catch (Exception e) {
            return e.HResult;  // numeric only; no XML, account, or credential output.
        }
    }
}

