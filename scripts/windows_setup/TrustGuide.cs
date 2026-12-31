using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.RegularExpressions;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyVersion("1.1.1.0")]
[assembly: System.Reflection.AssemblyInformationalVersion("1.1.1")]

namespace OperonSI
{
    internal static class TrustGuide
    {
        const string FileName = "OperonSI-Trust.cer";
        const string Title = "OperonSI · HTTPS";
        const string Header = "-----BEGIN CERTIFICATE-----";
        const string Footer = "-----END CERTIFICATE-----";

        // Exact DER NameConstraints issued by operonsi.lan_identity. No
        // additional DNS names or networks belong in a client trust anchor.
        const string LocalNames =
            "308188A08185" +
            "300B82096C6F63616C686F7374" + // localhost
            "300A87087F000000FF000000" +   // 127.0.0.0/8
            "300A87080A000000FF000000" +   // 10.0.0.0/8
            "300A8708AC100000FFF00000" +   // 172.16.0.0/12
            "300A8708C0A80000FFFF0000" +   // 192.168.0.0/16
            "3022872000000000000000000000000000000001FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF" + // ::1
            "30228720FC000000000000000000000000000000FE000000000000000000000000000000"; // fc00::/7

        static string Local(string zh, string en)
        {
            return CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "zh" ? zh : en;
        }

        [DllImport("crypt32.dll", SetLastError = true)]
        static extern bool CryptVerifyCertificateSignatureEx(IntPtr provider, uint encoding,
            uint subjectType, IntPtr subject, uint issuerType, IntPtr issuer, uint flags, IntPtr extra);

        static string Hex(byte[] bytes)
        {
            return BitConverter.ToString(bytes).Replace("-", "");
        }

        // Read one public PEM certificate, never an imported key container or remote path.
        static X509Certificate2 ReadCertificate()
        {
            string folder = AppDomain.CurrentDomain.BaseDirectory;
            string path = Path.Combine(folder, FileName);
            if (new Uri(path).IsUnc || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException();
            string pem;
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (file.Length < 128 || file.Length > 32768) throw new InvalidDataException();
                using (var reader = new StreamReader(file, new UTF8Encoding(false, true), false))
                    pem = reader.ReadToEnd().Trim();
            }
            if (!pem.StartsWith(Header, StringComparison.Ordinal) || !pem.EndsWith(Footer, StringComparison.Ordinal))
                throw new InvalidDataException();
            byte[] bytes = Convert.FromBase64String(pem.Substring(Header.Length, pem.Length - Header.Length - Footer.Length));
            if (X509Certificate2.GetCertContentType(bytes) != X509ContentType.Cert)
                throw new InvalidDataException();
            var certificate = new X509Certificate2(bytes);
            try
            {
                if (certificate.HasPrivateKey || Hex(certificate.RawData) != Hex(bytes))
                    throw new InvalidDataException();
                ValidateAuthority(certificate);
                return certificate;
            }
            catch
            {
                certificate.Reset();
                throw;
            }
        }

        static void ValidateAuthority(X509Certificate2 certificate)
        {
            DateTime now = DateTime.UtcNow;
            if (now < certificate.NotBefore.ToUniversalTime() || now >= certificate.NotAfter.ToUniversalTime() ||
                !Regex.IsMatch(certificate.Subject, @"\ACN=OperonSI LAN CA [a-f0-9]{32}\z") ||
                Hex(certificate.SubjectName.RawData) != Hex(certificate.IssuerName.RawData) ||
                certificate.SignatureAlgorithm.Value != "1.2.840.10045.4.3.2" ||
                certificate.PublicKey.Oid.Value != "1.2.840.10045.2.1" ||
                Hex(certificate.PublicKey.EncodedParameters.RawData) != "06082A8648CE3D030107")
                throw new InvalidDataException();

            var constraints = certificate.Extensions["2.5.29.19"] as X509BasicConstraintsExtension;
            var usage = certificate.Extensions["2.5.29.15"] as X509KeyUsageExtension;
            var eku = certificate.Extensions["2.5.29.37"] as X509EnhancedKeyUsageExtension;
            var permittedNames = certificate.Extensions["2.5.29.30"];
            if (permittedNames == null || !permittedNames.Critical || Hex(permittedNames.RawData) != LocalNames ||
                constraints == null || !constraints.Critical || !constraints.CertificateAuthority ||
                !constraints.HasPathLengthConstraint || constraints.PathLengthConstraint != 0 ||
                usage == null || !usage.Critical ||
                usage.KeyUsages != (X509KeyUsageFlags.KeyCertSign | X509KeyUsageFlags.CrlSign) ||
                eku == null || eku.EnhancedKeyUsages.Count != 1 ||
                eku.EnhancedKeyUsages[0].Value != "1.3.6.1.5.5.7.3.1")
                throw new InvalidDataException();

            // Verify the self-signature directly, without building a chain or fetching anything.
            const uint X509Encoding = 1, SubjectCertificate = 2, IssuerCertificate = 2;
            if (!CryptVerifyCertificateSignatureEx(IntPtr.Zero, X509Encoding, SubjectCertificate,
                certificate.Handle, IssuerCertificate, certificate.Handle, 0, IntPtr.Zero))
                throw new InvalidDataException();
            GC.KeepAlive(certificate);
        }

        static string Fingerprint(X509Certificate2 certificate)
        {
            using (var sha = SHA256.Create()) return Hex(sha.ComputeHash(certificate.RawData));
        }

        static void Inspect(X509Certificate2 certificate, string digest)
        {
            using (var output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)))
            {
                output.WriteLine("Subject=" + certificate.Subject);
                output.WriteLine("Issuer=" + certificate.Issuer);
                output.WriteLine("NotBefore=" + certificate.NotBefore.ToUniversalTime().ToString("o"));
                output.WriteLine("NotAfter=" + certificate.NotAfter.ToUniversalTime().ToString("o"));
                output.WriteLine("SHA256=" + digest);
                output.WriteLine(@"Store=CurrentUser\Root");
            }
        }

        static Label TextRow(string text, int y, int height)
        {
            return new Label { Left = 24, Top = y, Width = 650, Height = height, Text = text,
                               UseMnemonic = false, AutoEllipsis = false };
        }

        static bool Confirm(X509Certificate2 certificate, string digest)
        {
            using (var form = new Form())
            using (var text = new Font("Microsoft YaHei UI", 10))
            using (var mono = new Font("Consolas", 11))
            {
                form.Text = Title;
                form.Font = text;
                form.AutoScaleDimensions = new SizeF(96, 96);
                form.AutoScaleMode = AutoScaleMode.Dpi;
                form.ClientSize = new Size(700, 493);
                form.StartPosition = FormStartPosition.CenterScreen;
                form.FormBorderStyle = FormBorderStyle.FixedDialog;
                form.MinimizeBox = form.MaximizeBox = false;
                form.Controls.Add(TextRow(Local("核对 OperonSI 根证书", "Check the OperonSI root certificate"), 20, 28));
                form.Controls.Add(TextRow(Local("名称　", "Name    ") + certificate.Subject, 57, 26));
                form.Controls.Add(TextRow(Local("发行方　", "Issuer    ") + certificate.Issuer, 86, 26));
                form.Controls.Add(TextRow(Local("有效期　", "Valid    ") +
                    certificate.NotBefore.ToString("yyyy-MM-dd HH:mm") + "  –  " +
                    certificate.NotAfter.ToString("yyyy-MM-dd HH:mm") + Local("（本地时间）", " (local time)"), 115, 26));
                form.Controls.Add(TextRow(Local("证书 SHA-256 指纹", "Certificate SHA-256 fingerprint"), 155, 26));
                var fingerprint = new TextBox { Left = 24, Top = 181, Width = 650, Font = mono,
                    ReadOnly = true, TabStop = false, Text = digest, AccessibleName = "SHA-256" };
                form.Controls.Add(fingerprint);
                var warning = TextRow(Local(
                    "导入后，当前 Windows 用户将信任此根签发的证书，可能影响其他内网站点。请通过独立可信渠道向管理员核对上方指纹。无法核实请取消。",
                    "This root may also certify other local sites for your Windows account. Check the fingerprint with your administrator through a separate, trusted channel. Cancel if you cannot verify it."), 228, 77);
                warning.ForeColor = Color.Firebrick;
                form.Controls.Add(warning);
                form.Controls.Add(TextRow(Local("请粘贴管理员提供的完整 SHA-256 指纹。", "Paste the full SHA-256 fingerprint provided by your administrator."), 316, 26));
                var expected = new TextBox { Left = 24, Top = 347, Width = 650, Font = mono, MaxLength = 191,
                    AccessibleName = Local("管理员提供的指纹", "Administrator-provided fingerprint") };
                var status = TextRow("", 381, 30);
                var cancel = new Button { Left = 294, Top = 432, Width = 122, Height = 37,
                    DialogResult = DialogResult.Cancel, Text = Local("取消", "Cancel") };
                var trust = new Button { Left = 430, Top = 432, Width = 244, Height = 37,
                    Enabled = false, Text = Local("仅为当前用户导入", "Import for current user") };
                form.Controls.AddRange(new Control[] { expected, status, cancel, trust });
                form.CancelButton = cancel;
                form.AcceptButton = cancel;
                expected.TextChanged += delegate {
                    string cleaned = Regex.Replace(expected.Text, @"[:\s-]", "");
                    trust.Enabled = String.Equals(cleaned, digest, StringComparison.OrdinalIgnoreCase);
                    status.Text = cleaned.Length == 0 ? "" : trust.Enabled
                        ? Local("指纹一致。请确认您信任签发此证书的管理员。", "Match. Continue only if you trust this administrator.")
                        : Local("指纹不一致，无法导入。", "The fingerprints do not match. Import is disabled.");
                    status.ForeColor = trust.Enabled ? Color.DarkGreen : Color.Firebrick;
                };
                trust.Click += delegate {
                    if (!trust.Enabled) return;
                    if (MessageBox.Show(form, Local(
                        "您是否已核实指纹，并确认要将此证书添加到当前用户的“受信任的根证书颁发机构”？",
                        "Have you verified the fingerprint and agreed to add this certificate to your current user's Trusted Root Certification Authorities?"),
                        Title, MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
                        MessageBoxDefaultButton.Button2) == DialogResult.Yes)
                        form.DialogResult = DialogResult.OK;
                };
                form.Shown += delegate { expected.Focus(); };
                return form.ShowDialog() == DialogResult.OK;
            }
        }

        static void ImportForCurrentUser(X509Certificate2 certificate)
        {
            ValidateAuthority(certificate);
            var store = new X509Store(StoreName.Root, StoreLocation.CurrentUser);
            try
            {
                store.Open(OpenFlags.ReadWrite | OpenFlags.OpenExistingOnly);
                store.Add(certificate);
            }
            finally { store.Close(); }
        }

        [STAThread]
        static int Main(string[] args)
        {
            bool inspect = args.Length == 1 && args[0] == "--inspect";
            if (args.Length != 0 && !inspect) return 2;
            X509Certificate2 certificate = null;
            try
            {
                certificate = ReadCertificate();
                string digest = Fingerprint(certificate);
                if (inspect) { Inspect(certificate, digest); return 0; }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                if (!Confirm(certificate, digest)) return 8;
                ImportForCurrentUser(certificate);
                MessageBox.Show(Local("已为当前 Windows 用户导入证书。请重新打开浏览器。",
                    "The certificate has been imported for this Windows account. Reopen your browser."),
                    Title, MessageBoxButtons.OK, MessageBoxIcon.Information);
                return 0;
            }
            catch (Exception)
            {
                if (!inspect) MessageBox.Show(Local(
                    "无法验证或导入证书。请检查同一目录中的 OperonSI-Trust.cer，或联系管理员。",
                    "Could not validate or import the certificate. Check OperonSI-Trust.cer in this folder or contact your administrator."),
                    Title, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            finally { if (certificate != null) certificate.Reset(); }
        }
    }
}
