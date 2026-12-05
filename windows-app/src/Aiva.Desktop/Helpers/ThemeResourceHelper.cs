using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;

namespace Aiva.Desktop.Helpers;

public static class ThemeResourceHelper
{
    public static Brush GetBrush(FrameworkElement? scope, string key)
    {
        if (TryLookup(scope, key) is Brush brush)
        {
            return brush;
        }
        if (Application.Current.Resources.TryGetValue(key, out var appVal) && appVal is Brush appBrush)
        {
            return appBrush;
        }
        return new SolidColorBrush(Microsoft.UI.Colors.Transparent);
    }

    public static Windows.UI.Color GetColor(FrameworkElement? scope, string key)
    {
        if (GetBrush(scope, key) is SolidColorBrush scb)
        {
            return scb.Color;
        }
        return Microsoft.UI.Colors.Transparent;
    }

    private static object? TryLookup(FrameworkElement? scope, string key)
    {
        var themeKey = (scope?.ActualTheme ?? ElementTheme.Light) == ElementTheme.Dark ? "Dark" : "Light";

        foreach (var dict in Application.Current.Resources.MergedDictionaries)
        {
            if (dict.ThemeDictionaries.TryGetValue(themeKey, out var themeObj)
                && themeObj is ResourceDictionary td
                && td.TryGetValue(key, out var val))
            {
                return val;
            }
            if (dict.TryGetValue(key, out var topVal))
            {
                return topVal;
            }
        }

        if (Application.Current.Resources.ThemeDictionaries.TryGetValue(themeKey, out var rootThemeObj)
            && rootThemeObj is ResourceDictionary rootTd
            && rootTd.TryGetValue(key, out var rootVal))
        {
            return rootVal;
        }

        return null;
    }
}
