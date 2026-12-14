// The window of the Biruni GIS crash reporter (see CrashHandler.cs).
using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

namespace Biruni.Crash
{
    sealed class Strings
    {
        public string Title, Body, RecoveryFound, RecoveryOther, Privacy;
        public string Restart, Copy, Save, Close, Copied;
        public string ShowDetails, HideDetails, Reopen, SaveFilter;

        public static Strings For(bool arabic)
        {
            var s = new Strings();
            if (arabic)
            {
                s.Title = "توقّف بيروني عن العمل على نحو غير متوقَّع";
                s.Body = "نعتذر عن هذا الانقطاع. وقع خطأ داخلي اضطُرّ البرنامج بسببه إلى الإغلاق.";
                s.RecoveryFound = "عُثر على نسخة محفوظة تلقائيًا من مشروعك (الساعة {0})، وسيعرض عليك بيروني استرجاعها عند فتح المشروع.";
                s.RecoveryOther = "إن كانت لديك تغييرات لم تُحفظ، فسيعرض عليك بيروني عند التشغيل التالي استرجاع ما حُفظ منها تلقائيًا.";
                s.Privacy = "لا يُرسَل شيء عبر الإنترنت؛ يبقى التقرير على حاسوبك إلى أن تشاركه بنفسك.";
                s.Restart = "إعادة تشغيل بيروني";
                s.Copy = "نسخ التقرير";
                s.Save = "حفظ التقرير…";
                s.Close = "إغلاق";
                s.ShowDetails = "إظهار التفاصيل التقنية";
                s.HideDetails = "إخفاء التفاصيل التقنية";
                s.Reopen = "إعادة فتح المشروع: {0}";
                s.Copied = "تم النسخ";
                s.SaveFilter = "ملفات نصية (*.txt)|*.txt";
            }
            else
            {
                s.Title = "Biruni GIS closed unexpectedly";
                s.Body = "We are sorry for the interruption. An internal error forced the program to close.";
                s.RecoveryFound = "A recovery copy of your project was found (saved at {0}). Biruni will offer to restore it when the project opens.";
                s.RecoveryOther = "If you had unsaved changes, Biruni will offer to restore what was saved automatically at the next start.";
                s.Privacy = "Nothing is sent over the internet. The report stays on this computer unless you share it yourself.";
                s.Restart = "Restart Biruni GIS";
                s.Copy = "Copy report";
                s.Save = "Save report…";
                s.Close = "Close";
                s.ShowDetails = "Show technical details";
                s.HideDetails = "Hide technical details";
                s.Reopen = "Reopen the project: {0}";
                s.Copied = "Copied";
                s.SaveFilter = "Text files (*.txt)|*.txt";
            }
            return s;
        }
    }

    sealed class CrashForm : Form
    {
        static readonly Color Teal = Color.FromArgb(0x0F, 0x76, 0x6E);
        static readonly Color TealDark = Color.FromArgb(0x0B, 0x5C, 0x56);
        static readonly Color Amber = Color.FromArgb(0xFB, 0xBF, 0x24);
        static readonly Color StripBack = Color.FromArgb(0xDD, 0xF0, 0xEE);
        static readonly Color FooterBack = Color.FromArgb(0xF8, 0xFA, 0xFC);
        static readonly Color Rule = Color.FromArgb(0xE2, 0xE8, 0xF0);
        static readonly Color Ink = Color.FromArgb(0x1E, 0x29, 0x3B);
        static readonly Color Muted = Color.FromArgb(0x64, 0x74, 0x8B);

        const int FormWidth = 560;   // device-independent pixels

        readonly Session s;
        readonly Strings t;
        readonly float S;
        readonly bool rtl;
        readonly RightToLeft rtlMode;
        readonly bool test;

        CheckBox chkProject;
        LinkLabel link;
        TextBox details;
        Button btnRestart, btnCopy, btnSave, btnClose;
        System.Windows.Forms.Timer poll;
        System.Windows.Forms.Timer copiedTimer;
        string copyText;
        bool detailsShown;

        public bool RestartRequested;
        public bool ReopenProject;

        public CrashForm(Session session)
        {
            s = session;
            t = Strings.For(s.Arabic);
            rtl = s.Arabic;
            rtlMode = rtl ? RightToLeft.Yes : RightToLeft.No;
            test = s.TestMode;
            S = DeviceDpi / 96f;

            AutoScaleMode = AutoScaleMode.None;
            Font = new Font("Segoe UI", 9f);
            BackColor = Color.White;
            ForeColor = Ink;
            Text = t.Title;
            RightToLeft = rtlMode;
            RightToLeftLayout = rtl;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            AutoSize = true;
            AutoSizeMode = AutoSizeMode.GrowAndShrink;
            try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
            if (test)
            {
                ShowInTaskbar = false;
                StartPosition = FormStartPosition.Manual;
                Location = new Point(-32000, -32000);
            }
            else
            {
                ShowInTaskbar = true;
                StartPosition = FormStartPosition.CenterScreen;
                TopMost = true;
            }

            BuildLayout();
            Shown += delegate { if (!test) Activate(); };
            FormClosed += delegate
            {
                if (poll != null) poll.Stop();
                if (copiedTimer != null) copiedTimer.Stop();
            };
        }

        // a test window must never take the focus or show in Alt+Tab
        protected override bool ShowWithoutActivation { get { return test; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                if (test) cp.ExStyle |= 0x08000000 | 0x00000080;   // WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
                return cp;
            }
        }

        int D(int v) { return (int)Math.Round(v * S); }

        // ---- layout ---------------------------------------------------------------------------------------------

        void BuildLayout()
        {
            int width = D(FormWidth);
            int pad = D(24);
            int bodyW = width - 2 * pad;

            var root = new TableLayoutPanel();
            root.ColumnCount = 1;
            root.RowCount = 3;
            root.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, width));
            for (int i = 0; i < 3; i++) root.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            root.Margin = Padding.Empty;
            root.Padding = Padding.Empty;
            root.AutoSize = true;
            root.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            root.RightToLeft = rtlMode;
            root.Controls.Add(BuildHeader(width), 0, 0);
            root.Controls.Add(BuildBody(bodyW, pad), 0, 1);
            root.Controls.Add(BuildFooter(width), 0, 2);
            Controls.Add(root);

            // Enter restarts (when it can), Esc closes
            AcceptButton = btnRestart.Visible ? btnRestart : btnClose;
            CancelButton = btnClose;

            // the report is built in the background: show it as soon as it is there
            copyText = s.Report;
            poll = new System.Windows.Forms.Timer();
            poll.Interval = 100;
            poll.Tick += delegate { UpdateReport(); };
            poll.Start();
            UpdateReport();
        }

        Control BuildHeader(int width)
        {
            var wrap = new TableLayoutPanel();
            wrap.ColumnCount = 1;
            wrap.RowCount = 2;
            wrap.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, width));
            wrap.RowStyles.Add(new RowStyle(SizeType.Absolute, D(72)));
            wrap.RowStyles.Add(new RowStyle(SizeType.Absolute, D(2)));
            wrap.Size = new Size(width, D(74));
            wrap.Margin = Padding.Empty;
            wrap.Padding = Padding.Empty;
            wrap.RightToLeft = rtlMode;

            var head = new TableLayoutPanel();
            head.ColumnCount = 2;
            head.RowCount = 1;
            head.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, D(48) + D(14)));
            head.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            head.RowStyles.Add(new RowStyle(SizeType.Percent, 100f));
            head.Dock = DockStyle.Fill;
            head.BackColor = Teal;
            head.Margin = Padding.Empty;
            head.Padding = new Padding(D(24), 0, D(24), 0);
            head.RightToLeft = rtlMode;

            var logo = new PictureBox();
            logo.SizeMode = PictureBoxSizeMode.Zoom;
            logo.Size = new Size(D(48), D(48));
            logo.Anchor = AnchorStyles.None;
            logo.Margin = Padding.Empty;
            logo.BackColor = Color.Transparent;
            try
            {
                using (Stream st = Assembly.GetExecutingAssembly().GetManifestResourceStream("Biruni.logo.png"))
                    if (st != null) logo.Image = Image.FromStream(st);
            }
            catch { }
            head.Controls.Add(logo, 0, 0);

            var title = new Label();
            title.Text = t.Title;
            title.Font = new Font("Segoe UI Semibold", 13f);
            title.ForeColor = Color.White;
            title.BackColor = Color.Transparent;
            title.AutoSize = false;
            title.Dock = DockStyle.Fill;
            title.TextAlign = ContentAlignment.MiddleLeft;   // mirrored when right-to-left
            title.RightToLeft = rtlMode;
            title.Margin = Padding.Empty;
            head.Controls.Add(title, 1, 0);

            var rule = new Panel();
            rule.BackColor = Amber;
            rule.Dock = DockStyle.Fill;
            rule.Margin = Padding.Empty;

            wrap.Controls.Add(head, 0, 0);
            wrap.Controls.Add(rule, 0, 1);
            return wrap;
        }

        Label MakeLabel(string text, Font font, Color color, int width)
        {
            var l = new Label();
            l.Text = text;
            l.Font = font;
            l.ForeColor = color;
            l.AutoSize = false;
            l.UseMnemonic = false;
            l.RightToLeft = rtlMode;
            l.TextAlign = ContentAlignment.TopLeft;   // mirrored when right-to-left
            l.Margin = Padding.Empty;
            Size p = l.GetPreferredSize(new Size(width, 0));
            l.Size = new Size(width, p.Height);
            return l;
        }

        Control BuildBody(int bodyW, int pad)
        {
            var body = new TableLayoutPanel();
            body.ColumnCount = 1;
            body.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, bodyW));
            body.Padding = new Padding(pad, D(20), pad, D(12));
            body.Margin = Padding.Empty;
            body.AutoSize = true;
            body.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            body.RightToLeft = rtlMode;
            body.Dock = DockStyle.Fill;
            int row = 0;

            // the apology
            Label apology = MakeLabel(t.Body, new Font("Segoe UI", 10f), Ink, bodyW);
            apology.Margin = new Padding(0, 0, 0, D(14));
            AddRow(body, apology, ref row);

            // the recovery strip: a teal border on the starting side, text beside it
            string recText = s.RecoveryDefinite ? string.Format(t.RecoveryFound, s.RecoveryTime) : t.RecoveryOther;
            int border = D(4);
            int innerPad = D(12);
            Label rec = MakeLabel(recText, new Font("Segoe UI", 9.5f), Ink, bodyW - border - 2 * innerPad);
            rec.Dock = DockStyle.Fill;
            rec.Margin = new Padding(innerPad, D(10), innerPad, D(10));
            var strip = new TableLayoutPanel();
            strip.ColumnCount = 2;
            strip.RowCount = 1;
            strip.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, border));
            strip.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            strip.RowStyles.Add(new RowStyle(SizeType.Percent, 100f));
            strip.BackColor = StripBack;
            strip.Margin = new Padding(0, 0, 0, D(12));
            strip.Padding = Padding.Empty;
            strip.RightToLeft = rtlMode;
            strip.Size = new Size(bodyW, rec.Height + D(20));
            var edge = new Panel();
            edge.BackColor = Teal;
            edge.Dock = DockStyle.Fill;
            edge.Margin = Padding.Empty;
            strip.Controls.Add(edge, 0, 0);
            strip.Controls.Add(rec, 1, 0);
            AddRow(body, strip, ref row);

            // reopen the project (only when one was open and the file is still there)
            if (s.Project.Length > 0)
            {
                chkProject = new CheckBox();
                chkProject.Text = string.Format(t.Reopen, Path.GetFileName(s.Project));
                chkProject.AutoSize = false;
                chkProject.UseMnemonic = false;
                chkProject.Font = new Font("Segoe UI", 9.5f);
                chkProject.RightToLeft = rtlMode;
                chkProject.FlatStyle = FlatStyle.System;
                chkProject.Margin = new Padding(0, 0, 0, D(10));
                // a session that lasted under a minute probably crashed because of the project: do not offer it again
                chkProject.Checked = !(s.SessionSeconds >= 0 && s.SessionSeconds < 60);
                Size p = chkProject.GetPreferredSize(new Size(bodyW, 0));
                chkProject.Size = new Size(bodyW, Math.Max(p.Height, D(22)));
                AddRow(body, chkProject, ref row);
            }

            // technical details on request
            link = new LinkLabel();
            link.Text = t.ShowDetails;
            link.Font = new Font("Segoe UI", 9f);
            link.LinkColor = Teal;
            link.ActiveLinkColor = TealDark;
            link.VisitedLinkColor = Teal;
            link.AutoSize = false;
            link.UseMnemonic = false;
            link.RightToLeft = rtlMode;
            link.TextAlign = ContentAlignment.MiddleLeft;
            link.Margin = new Padding(0, 0, 0, D(6));
            link.Size = new Size(bodyW, D(22));
            link.LinkBehavior = LinkBehavior.HoverUnderline;
            link.Links.Add(0, link.Text.Length);
            link.LinkClicked += delegate { ToggleDetails(); };
            AddRow(body, link, ref row);

            details = new TextBox();
            details.Multiline = true;
            details.ReadOnly = true;
            details.WordWrap = false;
            details.ScrollBars = ScrollBars.Both;
            details.Font = new Font("Consolas", 9f);
            details.BackColor = Color.FromArgb(0xF1, 0xF5, 0xF9);
            details.ForeColor = Ink;
            details.BorderStyle = BorderStyle.FixedSingle;
            details.RightToLeft = RightToLeft.No;   // a technical report is read left to right
            details.Size = new Size(bodyW, D(180));
            details.Margin = new Padding(0, 0, 0, D(8));
            details.Visible = false;
            AddRow(body, details, ref row);

            // the privacy line
            Label priv = MakeLabel(t.Privacy, new Font("Segoe UI", 8.5f), Muted, bodyW);
            priv.Margin = new Padding(0, D(4), 0, 0);
            AddRow(body, priv, ref row);

            body.RowCount = row;
            return body;
        }

        void AddRow(TableLayoutPanel table, Control c, ref int row)
        {
            table.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            c.Dock = DockStyle.Fill;
            table.Controls.Add(c, 0, row);
            row++;
        }

        Control BuildFooter(int width)
        {
            var footer = new TableLayoutPanel();
            footer.ColumnCount = 2;
            footer.RowCount = 1;
            footer.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 100f));
            footer.ColumnStyles.Add(new ColumnStyle(SizeType.AutoSize));
            footer.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            footer.BackColor = FooterBack;
            footer.Padding = new Padding(D(24), D(14), D(24), D(14));
            footer.Margin = Padding.Empty;
            footer.AutoSize = true;
            footer.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            footer.MinimumSize = new Size(width, 0);
            footer.RightToLeft = rtlMode;
            footer.Paint += delegate (object o, PaintEventArgs e)
            {
                using (var pen = new Pen(Rule)) e.Graphics.DrawLine(pen, 0, 0, footer.Width, 0);
            };

            btnCopy = MakeButton(t.Copy, false);
            btnSave = MakeButton(t.Save, false);
            btnClose = MakeButton(t.Close, false);
            btnRestart = MakeButton(t.Restart, true);
            btnRestart.Visible = s.Launcher.Length > 0;
            btnCopy.Click += delegate { CopyReport(); };
            btnSave.Click += delegate { SaveReport(); };
            btnClose.Click += delegate { Close(); };
            btnRestart.Click += delegate
            {
                RestartRequested = true;
                ReopenProject = chkProject != null && chkProject.Checked;
                Close();
            };
            btnCopy.Enabled = false;
            btnSave.Enabled = false;

            // the tools on the starting side, the way out on the ending side (mirrored in Arabic)
            var tools = new FlowLayoutPanel();
            tools.FlowDirection = FlowDirection.LeftToRight;
            tools.WrapContents = false;
            tools.AutoSize = true;
            tools.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            tools.Margin = Padding.Empty;
            tools.Anchor = AnchorStyles.Left | AnchorStyles.Right;
            tools.RightToLeft = rtlMode;
            tools.Controls.Add(btnCopy);
            tools.Controls.Add(btnSave);

            var exits = new FlowLayoutPanel();
            exits.FlowDirection = FlowDirection.LeftToRight;
            exits.WrapContents = false;
            exits.AutoSize = true;
            exits.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            exits.Margin = Padding.Empty;
            exits.RightToLeft = rtlMode;
            exits.Controls.Add(btnClose);
            exits.Controls.Add(btnRestart);

            footer.Controls.Add(tools, 0, 0);
            footer.Controls.Add(exits, 1, 0);
            return footer;
        }

        Button MakeButton(string text, bool primary)
        {
            var b = new Button();
            b.Text = text;
            b.UseMnemonic = false;
            b.AutoSize = true;
            b.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            b.MinimumSize = new Size(D(92), D(34));
            b.Padding = new Padding(D(10), D(2), D(10), D(2));
            b.Margin = new Padding(D(3), 0, D(3), 0);
            b.RightToLeft = rtlMode;
            b.FlatStyle = FlatStyle.Flat;
            b.UseVisualStyleBackColor = false;
            b.Cursor = Cursors.Hand;
            b.Font = new Font("Segoe UI", 9f);
            if (primary)
            {
                b.BackColor = Teal;
                b.ForeColor = Color.White;
                b.FlatAppearance.BorderColor = Teal;
                b.FlatAppearance.MouseOverBackColor = TealDark;
                b.FlatAppearance.MouseDownBackColor = TealDark;
                b.Font = new Font("Segoe UI Semibold", 9f);
            }
            else
            {
                b.BackColor = Color.White;
                b.ForeColor = Ink;
                b.FlatAppearance.BorderColor = Color.FromArgb(0xCB, 0xD5, 0xE1);
                b.FlatAppearance.MouseOverBackColor = Color.FromArgb(0xF1, 0xF5, 0xF9);
            }
            return b;
        }

        // ---- behaviour ------------------------------------------------------------------------------------------

        bool reportShown;

        void UpdateReport()
        {
            if (reportShown || !s.Ready) return;
            reportShown = true;
            copyText = s.Report;
            details.Text = s.Report.Replace("\r\n", "\n").Replace("\n", "\r\n");
            details.SelectionStart = 0;
            details.SelectionLength = 0;
            btnCopy.Enabled = true;
            btnSave.Enabled = true;
            if (poll != null) poll.Stop();
        }

        void ToggleDetails()
        {
            detailsShown = !detailsShown;
            details.Visible = detailsShown;
            link.Text = detailsShown ? t.HideDetails : t.ShowDetails;
            link.Links.Clear();
            link.Links.Add(0, link.Text.Length);
        }

        void CopyReport()
        {
            try
            {
                Clipboard.SetDataObject(copyText, true, 5, 100);
            }
            catch
            {
                return;
            }
            btnCopy.Text = t.Copied;
            if (copiedTimer == null)
            {
                copiedTimer = new System.Windows.Forms.Timer();
                copiedTimer.Interval = 2000;
                copiedTimer.Tick += delegate { copiedTimer.Stop(); btnCopy.Text = t.Copy; };
            }
            copiedTimer.Stop();
            copiedTimer.Start();
        }

        void SaveReport()
        {
            using (var dlg = new SaveFileDialog())
            {
                dlg.Title = t.Save.TrimEnd('…');
                dlg.Filter = t.SaveFilter;
                dlg.FileName = "biruni-crash-" + s.Stamp + ".txt";
                dlg.RestoreDirectory = true;
                if (dlg.ShowDialog(this) != DialogResult.OK) return;
                try { File.WriteAllText(dlg.FileName, copyText, new System.Text.UTF8Encoding(false)); }
                catch (Exception ex) { MessageBox.Show(this, ex.Message, "Biruni GIS", MessageBoxButtons.OK, MessageBoxIcon.Error); }
            }
        }

        // ---- test mode --------------------------------------------------------------------------------------------

        // Off-screen: wait for the report, draw the window into dialog.png (and dialog-details.png), close.
        public void RunForTest()
        {
            Show();
            Pump(300);
            DateTime end = DateTime.Now.AddSeconds(20);
            while (!s.Ready && DateTime.Now < end) Pump(50);
            UpdateReport();
            Pump(300);
            SaveShot(Path.Combine(s.TestDir, "dialog.png"));
            ToggleDetails();
            Pump(300);
            SaveShot(Path.Combine(s.TestDir, "dialog-details.png"));
            ReopenProject = chkProject != null && chkProject.Checked;   // what Restart would do now (result.json)
            Close();
        }

        static void Pump(int ms)
        {
            DateTime end = DateTime.Now.AddMilliseconds(ms);
            while (DateTime.Now < end)
            {
                Application.DoEvents();
                Thread.Sleep(15);
            }
        }

        // PrintWindow draws the real window, including a right-to-left layout (DrawToBitmap can mirror it twice)
        void SaveShot(string path)
        {
            try
            {
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                using (var bmp = new Bitmap(Width, Height))
                {
                    using (Graphics g = Graphics.FromImage(bmp))
                    {
                        IntPtr hdc = g.GetHdc();
                        try { Native.PrintWindow(Handle, hdc, 2); }   // PW_RENDERFULLCONTENT
                        finally { g.ReleaseHdc(hdc); }
                    }
                    // a window with a mirrored layout comes out mirrored in an ordinary device context: turn it back
                    if (rtl) bmp.RotateFlip(RotateFlipType.RotateNoneFlipX);
                    bmp.Save(path, ImageFormat.Png);
                }
            }
            catch { }
        }
    }
}
