using System.Globalization;

namespace DevFlow;

internal static class Program
{
    internal static readonly string Root = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "DevFlow");
    private static readonly string SettingsFile = Path.Combine(Root, "workspace.txt");

    // Only the service origin and UI language are persisted by the native shell.
    internal static void Save(Uri server, bool english)
    {
        string temp = Path.Combine(Root, Path.GetRandomFileName());
        try
        {
            File.WriteAllLines(temp, [server.GetLeftPart(UriPartial.Authority), english ? "en-US" : "zh-CN"]);
            File.Move(temp, SettingsFile, true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            MessageBox.Show(english ? "Preferences could not be saved. Check access to your local application folder."
                : "无法保存偏好设置，请检查本机应用目录的写入权限。", "DevFlow",
                MessageBoxButtons.OK, MessageBoxIcon.Warning);
        }
    }

    [STAThread]
    static void Main()
    {
        ApplicationConfiguration.Initialize();
        bool english = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName != "zh";
        Uri? server = null;
        try
        {
            Directory.CreateDirectory(Root);
            if (File.Exists(SettingsFile))
            {
                var data = File.ReadAllLines(SettingsFile);
                ClientPolicy.TryServer(data.ElementAtOrDefault(0), out server);
                if (ClientPolicy.IsLocale(data.ElementAtOrDefault(1))) english = data[1] == "en-US";
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            MessageBox.Show(english ? "Cannot access the DevFlow folder under Local AppData."
                : "无法访问本机应用数据中的 DevFlow 目录。", "DevFlow",
                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }
        if (server is null)
        {
            using var dialog = new ConnectionDialog(null, english);
            if (dialog.ShowDialog() != DialogResult.OK || dialog.Server is null) return;
            server = dialog.Server;
            english = dialog.English;
            Save(server, english);
        }

        while (server is not null)
        {
            using var window = new MainWindow(server, english);
            Application.Run(window);
            english = window.English;
            server = window.NextServer;
            if (server is not null) Save(server, english);
        }
    }
}
