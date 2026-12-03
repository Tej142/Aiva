using Aiva.Core.Security;
using Aiva.Core.Services;
using Aiva.Desktop.Services;
using Aiva.Desktop.ViewModels;
using Aiva.Desktop.Views;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.UI.Xaml;

namespace Aiva.Desktop;

public partial class App : Application
{
    private const string SingleInstanceMutexName = "Local\\AIVA.Native.Desktop.SingleInstance";
    private const string WakeEventName = "Local\\AIVA.Native.Desktop.Wake";

    private Mutex? _singleInstanceMutex;
    private EventWaitHandle? _wakeEvent;
    private MainWindow? _mainWindow;

    public IServiceProvider Services { get; }

    public App()
    {
        InitializeComponent();
        Services = ConfigureServices();
    }

    private static IServiceProvider ConfigureServices()
    {
        var services = new ServiceCollection();
        services.AddSingleton<IConfigStore>(_ => new ConfigStore());
        services.AddSingleton<ISecureTokenStore>(_ => new DpapiTokenStore());
        services.AddSingleton<PermissionsStore>(_ => new PermissionsStore());
        services.AddSingleton<HttpClient>(_ => new HttpClient { Timeout = TimeSpan.FromSeconds(45) });
        services.AddSingleton<IAivaApiClient, AivaApiClient>();
        services.AddSingleton<AuthSessionService>();
        services.AddSingleton<UpdateService>();
        services.AddSingleton<VoiceAudioService>();
        services.AddSingleton<WakeWordService>();
        services.AddSingleton<NativeTrayService>();
        services.AddSingleton<HudPushClient>();

        services.AddSingleton<MainShellViewModel>();
        services.AddSingleton<LoginViewModel>();
        services.AddSingleton<MainWindow>();
        return services.BuildServiceProvider();
    }

    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        _singleInstanceMutex = new Mutex(true, SingleInstanceMutexName, out bool createdNew);
        _wakeEvent = new EventWaitHandle(false, EventResetMode.AutoReset, WakeEventName);

        if (!createdNew)
        {
            _wakeEvent.Set();
            Environment.Exit(0);
            return;
        }

        _mainWindow = Services.GetRequiredService<MainWindow>();
        bool startMinimized = Environment.GetCommandLineArgs().Any(a => a.Equals("--background", StringComparison.OrdinalIgnoreCase));
        if (!startMinimized)
        {
            _mainWindow.Activate();
        }

        _ = Task.Run(() =>
        {
            while (_wakeEvent.WaitOne())
            {
                _mainWindow.DispatcherQueue.TryEnqueue(() => _mainWindow.RestoreFromTray());
            }
        });
    }
}
