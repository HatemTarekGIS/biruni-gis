// Win32 declarations used by the Biruni GIS crash reporter (CrashHandler.cs, CrashForm.cs).
using System;
using System.Runtime.InteropServices;
using System.Text;

namespace Biruni.Crash
{
    static class Native
    {
        public const uint PROCESS_TERMINATE = 0x0001;
        public const uint PROCESS_VM_READ = 0x0010;
        public const uint PROCESS_QUERY_INFORMATION = 0x0400;
        public const uint SYNCHRONIZE = 0x00100000;
        public const uint THREAD_SUSPEND_RESUME = 0x0002;
        public const uint TH32CS_SNAPTHREAD = 0x00000004;
        public const uint WAIT_OBJECT_0 = 0;

        public static readonly IntPtr InvalidHandle = new IntPtr(-1);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr OpenProcess(uint access, bool inherit, uint pid);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool CloseHandle(IntPtr h);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool TerminateProcess(IntPtr h, uint exitCode);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern uint WaitForSingleObject(IntPtr h, uint milliseconds);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern bool ReadProcessMemory(IntPtr h, IntPtr address, byte[] buffer, IntPtr size, out IntPtr read);

        [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
        public static extern bool QueryFullProcessImageName(IntPtr h, uint flags, StringBuilder name, ref uint size);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr OpenThread(uint access, bool inherit, uint tid);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern uint SuspendThread(IntPtr h);

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern uint ResumeThread(IntPtr h);

        [StructLayout(LayoutKind.Sequential)]
        public struct THREADENTRY32
        {
            public uint dwSize;
            public uint cntUsage;
            public uint th32ThreadID;
            public uint th32OwnerProcessID;
            public int tpBasePri;
            public int tpDeltaPri;
            public uint dwFlags;
        }

        [DllImport("kernel32.dll", SetLastError = true)]
        public static extern IntPtr CreateToolhelp32Snapshot(uint flags, uint pid);

        [DllImport("kernel32.dll")]
        public static extern bool Thread32First(IntPtr snapshot, ref THREADENTRY32 entry);

        [DllImport("kernel32.dll")]
        public static extern bool Thread32Next(IntPtr snapshot, ref THREADENTRY32 entry);

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        public static extern uint GetLongPathName(string shortPath, StringBuilder longPath, uint bufferSize);

        // The Windows headers pack this structure to 4 bytes.
        [StructLayout(LayoutKind.Sequential, Pack = 4)]
        public struct MINIDUMP_EXCEPTION_INFORMATION
        {
            public uint ThreadId;
            public IntPtr ExceptionPointers;
            public int ClientPointers;
        }

        // dbghelp.dll from System32 (the engine folder has a copy of its own that is not ours to rely on).
        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("dbghelp.dll", SetLastError = true, EntryPoint = "MiniDumpWriteDump")]
        public static extern bool MiniDumpWriteDump(IntPtr process, uint pid, IntPtr file, int type,
            ref MINIDUMP_EXCEPTION_INFORMATION exception, IntPtr user, IntPtr callback);

        [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
        [DllImport("dbghelp.dll", SetLastError = true, EntryPoint = "MiniDumpWriteDump")]
        public static extern bool MiniDumpWriteDumpNoException(IntPtr process, uint pid, IntPtr file, int type,
            IntPtr exception, IntPtr user, IntPtr callback);

        [DllImport("user32.dll")]
        public static extern bool PrintWindow(IntPtr hwnd, IntPtr hdc, uint flags);

        public static string LongPath(string path)
        {
            try
            {
                path = System.IO.Path.GetFullPath(path);
                var sb = new StringBuilder(1024);
                uint n = GetLongPathName(path, sb, (uint)sb.Capacity);
                return n > 0 && n < sb.Capacity ? sb.ToString() : path;
            }
            catch
            {
                return path;
            }
        }
    }
}
