namespace Aiva.Core.Models;

/// <summary>Navigation sections in the AIVA Desktop sidebar.</summary>
public enum AppSection
{
    Home,
    Chat,
    Projects,
    Automation,
    Devices,
    Tools,
    Discovery,
    Memory,
    Settings,
    Help
}

/// <summary>Theme preference persisted by the user.</summary>
public enum ThemePreference
{
    System,
    Light,
    Dark
}

/// <summary>Voice experience state for Jarvis-style listening/thinking/speaking animation.</summary>
public enum VoiceInteractionState
{
    Idle,
    Listening,
    FollowUp,
    Thinking,
    Speaking
}

/// <summary>WebSocket device agent connectivity state.</summary>
public enum DeviceConnectionState
{
    Disconnected,
    Connecting,
    Connected,
    Reconnecting,
    VerificationRequired,
    Revoked,
    Unregistered,
    Error
}
