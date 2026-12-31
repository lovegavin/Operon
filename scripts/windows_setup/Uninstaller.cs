using System;
using System.Windows.Forms;

// Retired installer layouts cannot safely infer a portable root. See
// docs/protocol/identity.md for the local installation's removal tool.
static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 0)
            MessageBox.Show("此旧版入口不能卸载根。请由本机安装者在目标根目录运行 uninstall.cmd，管理 60 天卸载计划。",
                "OperonSI", MessageBoxButtons.OK, MessageBoxIcon.Information);
        return 8;
    }
}
