// Modern, monochrome WPF installer/uninstaller shell for Luma Downloader.
// Built with .NET Framework 4.x (no external runtime or third-party UI package).
// The interactive shell drives the Inno Setup silent kernel embedded as "payload";
// silent CLI flags are forwarded verbatim so CI and in-app updates stay compatible.
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Effects;
using Microsoft.Win32;
using WinForms = System.Windows.Forms;

[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]

internal static class LumaConfig
{
    public const string Product = "Luma Downloader · 微光下载器";
    public const string LanguageKeyPath = @"Software\LumaDownloader\Setup";
    public const long RequiredBytes = 521L * 1024 * 1024;
    public const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\{B9D3A74E-6C12-4F5A-8B2E-4C7A1E8F9D01}_is1";

    public static string Version { get { return LumaBuildInfo.Version; } }
    public static string Lang = "zh-CN";
    public static string Preview = "";
    public static string PreviewDir = "";
    public static int PreviewProgress = 64;
    public static bool PreviewUpgrade = false;
    public static bool Silent = false;
    public static string SilentUiLang = "";
    public static string RelaunchFlag = "";
    public static readonly List<string> ForwardedArgs = new List<string>();
    public static string AppDir = "";
    public static bool IsUninstaller =
#if MODE_UNINSTALL
        true;
#else
        false;
#endif

    public static string T(string key) { return LumaStrings.Get(Lang, key); }

    public static string ReadPreferenceLanguage()
    {
        try
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(LanguageKeyPath))
            {
                if (key != null)
                {
                    string v = key.GetValue("Language") as string;
                    if (v == "zh-CN" || v == "en-US") return v;
                }
            }
        }
        catch { }
        return "zh-CN";
    }

    public static string ReadInstalledLanguage(string appDir)
    {
        if (!string.IsNullOrEmpty(appDir))
        {
            string ini = Path.Combine(appDir, "luma-install.ini");
            if (File.Exists(ini))
            {
                var sb = new StringBuilder(32);
                GetPrivateProfileString("ui", "lang", "", sb, (uint)sb.Capacity, ini);
                string v = sb.ToString().Trim();
                if (v == "zh-CN" || v == "en-US") return v;
            }
        }
        return ReadPreferenceLanguage();
    }

    public static void SavePreferenceLanguage(string lang)
    {
        if (Preview != "" || Silent) return;
        try
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(LanguageKeyPath))
            {
                if (key != null) key.SetValue("Language", lang, RegistryValueKind.String);
            }
        }
        catch { }
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern uint GetPrivateProfileString(string lpAppName, string lpKeyName, string lpDefault, StringBuilder lpReturnedString, uint nSize, string lpFileName);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    internal static extern bool GetDiskFreeSpaceEx(string lpDirectoryName, out ulong lpFreeBytesAvailable, out ulong lpTotalNumberOfBytes, out ulong lpTotalNumberOfFreeBytes);

    [DllImport("user32.dll")]
    internal static extern bool SetProcessDpiAwarenessContext(IntPtr value);

    [DllImport("user32.dll")]
    internal static extern bool SetProcessDPIAware();

    public static void EnableHighDpi()
    {
        try
        {
            // PerMonitorV2 = -4
            SetProcessDpiAwarenessContext(new IntPtr(-4));
        }
        catch
        {
            try { SetProcessDPIAware(); } catch { }
        }
    }
}

internal static class LumaStyles
{
    public const string Xaml = @"
<ResourceDictionary xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation'
                    xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'>
  <SolidColorBrush x:Key='Bg' Color='#F3F6FC'/>
  <SolidColorBrush x:Key='Surface' Color='#FFFFFF'/>
  <SolidColorBrush x:Key='SurfaceAlt' Color='#F8FAFF'/>
  <SolidColorBrush x:Key='SurfaceHover' Color='#E4ECF7'/>
  <SolidColorBrush x:Key='Border' Color='#DBE3F0'/>
  <SolidColorBrush x:Key='BorderStrong' Color='#BCC8DC'/>
  <SolidColorBrush x:Key='Text' Color='#101B2D'/>
  <SolidColorBrush x:Key='TextMuted' Color='#445269'/>
  <SolidColorBrush x:Key='TextFaint' Color='#6E7D96'/>
  <SolidColorBrush x:Key='Accent' Color='#1A65D6'/>
  <SolidColorBrush x:Key='AccentHover' Color='#1454B8'/>
  <SolidColorBrush x:Key='AccentPressed' Color='#0E4396'/>
  <SolidColorBrush x:Key='AccentSoft' Color='#D8E4FF'/>
  <SolidColorBrush x:Key='SelectionText' Color='#001C3B'/>
  <SolidColorBrush x:Key='Success' Color='#127453'/>
  <SolidColorBrush x:Key='SuccessSoft' Color='#DDF4EA'/>
  <SolidColorBrush x:Key='Danger' Color='#BA1A1A'/>
  <SolidColorBrush x:Key='DangerSoft' Color='#FFDAD6'/>

  <Style x:Key='PrimaryButton' TargetType='Button'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='14'/>
    <Setter Property='FontWeight' Value='SemiBold'/>
    <Setter Property='Foreground' Value='#FFFFFF'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='#1A65D6' BorderBrush='Transparent' BorderThickness='0' CornerRadius='10' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center' RecognizesAccessKey='True'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#1454B8'/></Trigger>
            <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Background' Value='#0E4396'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#0B3270'/><Setter TargetName='B' Property='BorderThickness' Value='2'/></Trigger>
            <Trigger Property='IsEnabled' Value='False'><Setter TargetName='B' Property='Background' Value='#E4ECF7'/><Setter Property='Foreground' Value='#7A8AA3'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='DangerButton' TargetType='Button'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='14'/>
    <Setter Property='FontWeight' Value='SemiBold'/>
    <Setter Property='Foreground' Value='#FFFFFF'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='#BA1A1A' BorderBrush='Transparent' BorderThickness='0' CornerRadius='10' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center' RecognizesAccessKey='True'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#9E1515'/></Trigger>
            <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Background' Value='#841111'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#630B0B'/><Setter TargetName='B' Property='BorderThickness' Value='2'/></Trigger>
            <Trigger Property='IsEnabled' Value='False'><Setter TargetName='B' Property='Background' Value='#F2D8D8'/><Setter Property='Foreground' Value='#9A7272'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='SecondaryButton' TargetType='Button'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='13'/>
    <Setter Property='FontWeight' Value='SemiBold'/>
    <Setter Property='Foreground' Value='#101B2D'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='#FFFFFF' BorderBrush='#D5DFEE' BorderThickness='1' CornerRadius='10' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center' RecognizesAccessKey='True'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#F5F8FD'/><Setter TargetName='B' Property='BorderBrush' Value='#9FB1CC'/></Trigger>
            <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Background' Value='#E8EEF8'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1.5'/></Trigger>
            <Trigger Property='IsEnabled' Value='False'><Setter Property='Foreground' Value='#7A8AA3'/><Setter TargetName='B' Property='Background' Value='#F8FAFF'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='LinkButton' TargetType='Button'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='12.5'/>
    <Setter Property='Foreground' Value='#1A65D6'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='Transparent' CornerRadius='8' Padding='12,6'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#EAF1FF'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='LangToggle' TargetType='Button'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='11'/>
    <Setter Property='Foreground' Value='#6E7D96'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='Transparent' CornerRadius='6' Padding='7,3' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#E8EEF8'/></Trigger>
            <Trigger Property='Tag' Value='active'>
              <Setter TargetName='B' Property='Background' Value='#DCE7FF'/>
              <Setter Property='Foreground' Value='#0B2A5A'/>
              <Setter Property='FontWeight' Value='SemiBold'/>
            </Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='WinButton' TargetType='Button'>
    <Setter Property='Foreground' Value='#52617A'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='Transparent' CornerRadius='7' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#EBF0F8'/><Setter Property='Foreground' Value='#101B2D'/></Trigger>
            <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Background' Value='#DCE4F2'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='WinCloseButton' TargetType='Button'>
    <Setter Property='Foreground' Value='#52617A'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Button'>
          <Border x:Name='B' Background='Transparent' CornerRadius='7' SnapsToDevicePixels='True'>
            <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Background' Value='#FBEAEA'/><Setter Property='Foreground' Value='#B3261E'/></Trigger>
            <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Background' Value='#F4D5D5'/><Setter Property='Foreground' Value='#8E1B14'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='PathBox' TargetType='TextBox'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='12.5'/>
    <Setter Property='Foreground' Value='#101B2D'/>
    <Setter Property='VerticalContentAlignment' Value='Center'/>
    <Setter Property='Padding' Value='12,0'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='TextBox'>
          <Border x:Name='B' Background='#FFFFFF' BorderBrush='#D0DBE9' BorderThickness='1' CornerRadius='9' SnapsToDevicePixels='True'>
            <ScrollViewer x:Name='PART_ContentHost' VerticalAlignment='Center'/>
          </Border>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#8FA1BC'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='B' Property='BorderThickness' Value='1.5'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='LumaProgressBar' TargetType='ProgressBar'>
    <Setter Property='Height' Value='7'/>
    <Setter Property='Background' Value='#E4ECF7'/>
    <Setter Property='Foreground' Value='#1A65D6'/>
    <Setter Property='BorderThickness' Value='0'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='ProgressBar'>
          <Grid x:Name='TemplateRoot' SnapsToDevicePixels='True'>
            <Border x:Name='PART_Track' Background='{TemplateBinding Background}' CornerRadius='3.5' Height='{TemplateBinding Height}'/>
            <Border x:Name='PART_Indicator' Background='{TemplateBinding Foreground}' CornerRadius='3.5' Height='{TemplateBinding Height}' HorizontalAlignment='Left'/>
          </Grid>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='SlimScrollThumb' TargetType='Thumb'>
    <Setter Property='OverridesDefaultStyle' Value='True'/>
    <Setter Property='IsTabStop' Value='False'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='Thumb'>
          <Border x:Name='T' Background='#CBD6E6' CornerRadius='3' Margin='1,2'/>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='T' Property='Background' Value='#9AAEC9'/></Trigger>
            <Trigger Property='IsDragging' Value='True'><Setter TargetName='T' Property='Background' Value='#738AAA'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='SlimScrollPageButton' TargetType='RepeatButton'>
    <Setter Property='OverridesDefaultStyle' Value='True'/>
    <Setter Property='Background' Value='Transparent'/>
    <Setter Property='Focusable' Value='False'/>
    <Setter Property='IsTabStop' Value='False'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='RepeatButton'><Border Background='Transparent'/></ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='SlimScrollBar' TargetType='ScrollBar'>
    <Setter Property='OverridesDefaultStyle' Value='True'/>
    <Setter Property='Width' Value='8'/>
    <Setter Property='Background' Value='Transparent'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='ScrollBar'>
          <Grid Background='Transparent'>
            <Track x:Name='PART_Track' IsDirectionReversed='True'>
              <Track.DecreaseRepeatButton><RepeatButton Style='{StaticResource SlimScrollPageButton}' Command='ScrollBar.PageUpCommand'/></Track.DecreaseRepeatButton>
              <Track.Thumb><Thumb Style='{StaticResource SlimScrollThumb}' MinHeight='28'/></Track.Thumb>
              <Track.IncreaseRepeatButton><RepeatButton Style='{StaticResource SlimScrollPageButton}' Command='ScrollBar.PageDownCommand'/></Track.IncreaseRepeatButton>
            </Track>
          </Grid>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>

  <Style x:Key='LumaCheckBox' TargetType='CheckBox'>
    <Setter Property='FontFamily' Value='Microsoft YaHei UI'/>
    <Setter Property='FontSize' Value='13'/>
    <Setter Property='Foreground' Value='#101B2D'/>
    <Setter Property='Cursor' Value='Hand'/>
    <Setter Property='Template'>
      <Setter.Value>
        <ControlTemplate TargetType='CheckBox'>
          <Grid SnapsToDevicePixels='True'>
            <Grid.ColumnDefinitions><ColumnDefinition Width='18'/><ColumnDefinition Width='*'/></Grid.ColumnDefinitions>
            <Border x:Name='Box' Width='18' Height='18' CornerRadius='5' Background='#FFFFFF' BorderBrush='#C3CFE0' BorderThickness='1.5' VerticalAlignment='Center'>
              <Path x:Name='Tick' Data='M1,5 L4.2,8.2 L10.5,1.5' Width='10' Height='8' Stretch='Uniform' Stroke='#FFFFFF' StrokeThickness='2' StrokeStartLineCap='Round' StrokeEndLineCap='Round' StrokeLineJoin='Round' Visibility='Collapsed' HorizontalAlignment='Center' VerticalAlignment='Center'/>
            </Border>
            <ContentPresenter Grid.Column='1' Margin='10,0,0,0' VerticalAlignment='Center' RecognizesAccessKey='True'/>
          </Grid>
          <ControlTemplate.Triggers>
            <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='Box' Property='BorderBrush' Value='#1A65D6'/></Trigger>
            <Trigger Property='IsChecked' Value='True'><Setter TargetName='Box' Property='Background' Value='#1A65D6'/><Setter TargetName='Box' Property='BorderBrush' Value='#1A65D6'/><Setter TargetName='Tick' Property='Visibility' Value='Visible'/></Trigger>
            <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='Box' Property='BorderBrush' Value='#0E4396'/><Setter TargetName='Box' Property='BorderThickness' Value='2'/></Trigger>
            <Trigger Property='IsEnabled' Value='False'><Setter Property='Foreground' Value='#6E7D96'/><Setter TargetName='Box' Property='Background' Value='#E4ECF7'/></Trigger>
          </ControlTemplate.Triggers>
        </ControlTemplate>
      </Setter.Value>
    </Setter>
  </Style>
</ResourceDictionary>";
}

internal static class LumaViews
{
    public const string Main = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Margin='40,16,40,26'>
  <Grid.RowDefinitions>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/>
  </Grid.RowDefinitions>
  <Image x:Name='BrandIcon' Grid.Row='0' Width='56' Height='56' HorizontalAlignment='Center' Margin='0,2,0,12' RenderOptions.BitmapScalingMode='HighQuality'/>
  <TextBlock x:Name='Title' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='22' FontWeight='Bold' Foreground='#101B2D' HorizontalAlignment='Center'/>
  <Border Grid.Row='2' Background='#EEF3FB' CornerRadius='10' Padding='9,2' HorizontalAlignment='Center' Margin='0,7,0,0'>
    <TextBlock x:Name='Version' FontFamily='Segoe UI' FontSize='11.5' FontWeight='SemiBold' Foreground='#5A6B86'/>
  </Border>
  <TextBlock x:Name='Subtitle' Grid.Row='3' FontFamily='Microsoft YaHei UI' FontSize='12.5' Foreground='#4E5D75' HorizontalAlignment='Center' TextAlignment='Center' TextWrapping='Wrap' LineHeight='20' MaxWidth='410' Margin='0,12,0,18'/>
  <Border Grid.Row='4' Background='#F7F9FD' BorderBrush='#E2E9F4' BorderThickness='1' CornerRadius='11' Padding='14,12' Margin='0,0,0,14'>
    <StackPanel>
      <TextBlock x:Name='PathLabel' FontFamily='Microsoft YaHei UI' FontSize='12' FontWeight='SemiBold' Foreground='#4E5D75' Margin='0,0,0,7'/>
      <Grid>
        <Grid.ColumnDefinitions><ColumnDefinition Width='*'/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
        <TextBox x:Name='PathBox' Style='{StaticResource PathBox}' Height='38'/>
        <Button x:Name='BrowseButton' Grid.Column='1' Style='{StaticResource SecondaryButton}' Width='120' Height='38' Margin='10,0,0,0'/>
      </Grid>
      <TextBlock x:Name='SpaceHint' FontFamily='Microsoft YaHei UI' FontSize='11.5' Foreground='#6E7D96' TextWrapping='Wrap' Margin='2,7,0,0'/>
      <StackPanel Orientation='Horizontal' Margin='2,10,0,0'>
        <CheckBox x:Name='DesktopCheck' Style='{StaticResource LumaCheckBox}' Margin='0,0,20,0'/>
        <CheckBox x:Name='StartMenuCheck' Style='{StaticResource LumaCheckBox}'/>
      </StackPanel>
    </StackPanel>
  </Border>
  <Border x:Name='AgreeBox' Grid.Row='5' Background='#F7F9FD' BorderBrush='#E2E9F4' BorderThickness='1' CornerRadius='10' Padding='14,10' Margin='0,0,0,16'>
    <StackPanel>
      <CheckBox x:Name='AgreeCheck' Style='{StaticResource LumaCheckBox}' HorizontalAlignment='Center'>
        <TextBlock FontFamily='Microsoft YaHei UI' FontSize='12.5' Foreground='#445269' TextWrapping='Wrap' MaxWidth='400'>
          <Run x:Name='AgreePrefix'/><Hyperlink x:Name='LicenseLink' TextDecorations='Underline' Foreground='#1A65D6'><Run x:Name='LicenseLinkText'/></Hyperlink>
        </TextBlock>
      </CheckBox>
      <TextBlock x:Name='AgreeHint' FontFamily='Microsoft YaHei UI' FontSize='11.5' Foreground='#B3261E' HorizontalAlignment='Center' Margin='0,6,0,0' Visibility='Collapsed'/>
    </StackPanel>
  </Border>
  <Button x:Name='InstallButton' Grid.Row='6' Style='{StaticResource PrimaryButton}' Width='240' Height='44' HorizontalAlignment='Center'/>
  <TextBlock x:Name='Footer' Grid.Row='9' FontFamily='Microsoft YaHei UI' FontSize='11.5' Foreground='#8694AB' HorizontalAlignment='Center' Margin='0,14,0,0'/>
</Grid>";

    public const string Custom = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Margin='38,14,38,30'>
  <Grid.RowDefinitions>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/>
  </Grid.RowDefinitions>
  <TextBlock x:Name='Title' Grid.Row='0' FontFamily='Microsoft YaHei UI' FontSize='20' FontWeight='Bold' Foreground='#101B2D' Margin='0,0,0,22'/>
  <TextBlock x:Name='PathLabel' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='12' FontWeight='SemiBold' Foreground='#4E5D75' Margin='0,0,0,8'/>
  <Grid Grid.Row='2'>
    <Grid.ColumnDefinitions><ColumnDefinition Width='*'/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
    <TextBox x:Name='PathBox' Style='{StaticResource PathBox}' Height='40'/>
    <Button x:Name='BrowseButton' Grid.Column='1' Style='{StaticResource SecondaryButton}' Width='120' Height='40' Margin='10,0,0,0'/>
  </Grid>
  <TextBlock x:Name='SpaceHint' Grid.Row='3' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#6E7D96' TextWrapping='Wrap' Margin='2,10,0,0'/>
  <Border Grid.Row='4' Background='#E6ECF5' Height='1' Margin='0,22,0,20'/>
  <TextBlock x:Name='OptionsLabel' Grid.Row='5' FontFamily='Microsoft YaHei UI' FontSize='12' FontWeight='SemiBold' Foreground='#4E5D75' Margin='0,0,0,14'/>
  <CheckBox x:Name='DesktopCheck' Grid.Row='6' Style='{StaticResource LumaCheckBox}' Margin='0,0,0,14'/>
  <CheckBox x:Name='StartMenuCheck' Grid.Row='7' Style='{StaticResource LumaCheckBox}'/>
  <Grid Grid.Row='9' Margin='0,34,0,0'>
    <Grid.ColumnDefinitions><ColumnDefinition Width='*'/><ColumnDefinition Width='Auto'/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
    <Button x:Name='BackButton' Grid.Column='1' Style='{StaticResource SecondaryButton}' Width='96' Height='42' Margin='0,0,10,0'/>
    <Button x:Name='InstallButton' Grid.Column='2' Style='{StaticResource PrimaryButton}' Width='156' Height='42'/>
  </Grid>
</Grid>";

    public const string Progress = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Margin='40,22,40,34'>
  <Grid.RowDefinitions>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/>
  </Grid.RowDefinitions>
  <Image x:Name='BrandIcon' Grid.Row='0' Width='52' Height='52' HorizontalAlignment='Center' Margin='0,2,0,16' RenderOptions.BitmapScalingMode='HighQuality'/>
  <TextBlock x:Name='Title' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='19' FontWeight='Bold' Foreground='#101B2D' HorizontalAlignment='Center'/>
  <TextBlock x:Name='Stage' Grid.Row='2' FontFamily='Microsoft YaHei UI' FontSize='13' Foreground='#4E5D75' HorizontalAlignment='Center' Margin='0,8,0,26'/>
  <TextBlock x:Name='Percent' Grid.Row='3' FontFamily='Segoe UI' FontSize='12' FontWeight='SemiBold' Foreground='#445269' HorizontalAlignment='Right' Margin='0,0,0,7'/>
  <ProgressBar x:Name='Bar' Grid.Row='4' Style='{StaticResource LumaProgressBar}' Minimum='0' Maximum='100' Value='0'/>
  <TextBlock x:Name='Hint' Grid.Row='5' FontFamily='Microsoft YaHei UI' FontSize='11.5' Foreground='#7B8AA1' HorizontalAlignment='Center' Margin='0,16,0,0'/>
  <Border x:Name='RunningBanner' Grid.Row='6' Background='#F7F9FD' BorderBrush='#CBD6E6' BorderThickness='1' CornerRadius='10' Padding='14' Margin='0,18,0,0' Visibility='Collapsed'>
    <StackPanel>
      <TextBlock x:Name='RunningTitle' FontFamily='Microsoft YaHei UI' FontSize='13' FontWeight='SemiBold' Foreground='#101B2D' TextWrapping='Wrap'/>
      <TextBlock x:Name='RunningBody' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#445269' TextWrapping='Wrap' Margin='0,6,0,10'/>
      <StackPanel Orientation='Horizontal' HorizontalAlignment='Right'>
        <Button x:Name='RetryButton' Style='{StaticResource SecondaryButton}' Height='32' Padding='14,0' Margin='0,0,8,0'/>
        <Button x:Name='ExitButton' Style='{StaticResource PrimaryButton}' Height='32' Padding='14,0'/>
      </StackPanel>
    </StackPanel>
  </Border>
</Grid>";

    public const string Complete = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Margin='40,22,40,34'>
  <Grid.RowDefinitions>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/>
  </Grid.RowDefinitions>
  <Border Width='58' Height='58' CornerRadius='29' Background='#E6F5EE' BorderBrush='#B6E0CC' BorderThickness='1' HorizontalAlignment='Center' Margin='0,4,0,20'>
    <Path Data='M1.5,9.5 L8,16 L22.5,2' Width='24' Height='18' Stretch='Uniform' Stroke='#127453' StrokeThickness='2.8' StrokeStartLineCap='Round' StrokeEndLineCap='Round' StrokeLineJoin='Round' HorizontalAlignment='Center' VerticalAlignment='Center'/>
  </Border>
  <TextBlock x:Name='Title' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='21' FontWeight='Bold' Foreground='#101B2D' HorizontalAlignment='Center' TextAlignment='Center'/>
  <TextBlock x:Name='Body' Grid.Row='2' FontFamily='Microsoft YaHei UI' FontSize='13' Foreground='#4E5D75' HorizontalAlignment='Center' TextAlignment='Center' TextWrapping='Wrap' LineHeight='21' MaxWidth='380' Margin='0,12,0,30'/>
  <Grid Grid.Row='3' HorizontalAlignment='Center'>
    <Grid.ColumnDefinitions><ColumnDefinition Width='Auto'/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
    <Button x:Name='SecondaryButton' Grid.Column='0' Style='{StaticResource SecondaryButton}' Width='112' Height='42' Margin='0,0,12,0'/>
    <Button x:Name='PrimaryButton' Grid.Column='1' Style='{StaticResource PrimaryButton}' Width='176' Height='42'/>
  </Grid>
</Grid>";

    public const string UninstallConfirm = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Margin='38,16,38,30'>
  <Grid.RowDefinitions>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
    <RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/>
  </Grid.RowDefinitions>
  <Image x:Name='BrandIcon' Grid.Row='0' Width='52' Height='52' HorizontalAlignment='Center' Margin='0,2,0,14' RenderOptions.BitmapScalingMode='HighQuality'/>
  <TextBlock x:Name='Title' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='20' FontWeight='Bold' Foreground='#101B2D' HorizontalAlignment='Center'/>
  <TextBlock x:Name='Subtitle' Grid.Row='2' FontFamily='Microsoft YaHei UI' FontSize='12.5' Foreground='#4E5D75' HorizontalAlignment='Center' TextAlignment='Center' TextWrapping='Wrap' Margin='0,8,0,20'/>
  <Border Grid.Row='3' Background='#F7F9FD' BorderBrush='#E2E9F4' BorderThickness='1' CornerRadius='10' Padding='16,13' Margin='0,0,0,18'>
    <StackPanel>
      <Grid Margin='0,0,0,9'>
        <Grid.ColumnDefinitions><ColumnDefinition Width='Auto'/><ColumnDefinition Width='*'/></Grid.ColumnDefinitions>
        <TextBlock x:Name='VersionLabel' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#6E7D96' Margin='0,0,16,0'/>
        <TextBlock x:Name='VersionValue' Grid.Column='1' FontFamily='Segoe UI' FontSize='12' FontWeight='SemiBold' Foreground='#101B2D' HorizontalAlignment='Right'/>
      </Grid>
      <Grid>
        <Grid.ColumnDefinitions><ColumnDefinition Width='Auto'/><ColumnDefinition Width='*'/></Grid.ColumnDefinitions>
        <TextBlock x:Name='LocationLabel' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#6E7D96' Margin='0,0,16,0'/>
        <TextBlock x:Name='LocationValue' Grid.Column='1' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#26344B' HorizontalAlignment='Right' TextTrimming='CharacterEllipsis'/>
      </Grid>
    </StackPanel>
  </Border>
  <CheckBox x:Name='KeepCheck' Grid.Row='4' Style='{StaticResource LumaCheckBox}' FontWeight='SemiBold'/>
  <TextBlock x:Name='KeepDesc' Grid.Row='5' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#56657D' TextWrapping='Wrap' LineHeight='19' Margin='28,7,0,0'/>
  <Border x:Name='ClearWarn' Grid.Row='6' Background='#FFF6F5' BorderBrush='#E7B9B9' BorderThickness='1' CornerRadius='9' Padding='13,10' Margin='0,14,0,0' Visibility='Collapsed'>
    <TextBlock x:Name='ClearWarnText' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#9B1C1C' TextWrapping='Wrap' LineHeight='18'/>
  </Border>
  <Border x:Name='RunningBanner' Grid.Row='7' Background='#F7F9FD' BorderBrush='#CBD6E6' BorderThickness='1' CornerRadius='9' Padding='13,10' Margin='0,12,0,0' Visibility='Collapsed'>
    <StackPanel>
      <TextBlock x:Name='RunningTitle' FontFamily='Microsoft YaHei UI' FontSize='12.5' FontWeight='SemiBold' Foreground='#101B2D'/>
      <TextBlock x:Name='RunningBody' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#445269' TextWrapping='Wrap' Margin='0,5,0,0'/>
    </StackPanel>
  </Border>
  <Grid Grid.Row='8' Margin='0,26,0,0'>
    <Grid.ColumnDefinitions><ColumnDefinition Width='*'/><ColumnDefinition Width='Auto'/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
    <Button x:Name='CancelButton' Grid.Column='1' Style='{StaticResource SecondaryButton}' Width='96' Height='42' Margin='0,0,10,0'/>
    <Button x:Name='UninstallButton' Grid.Column='2' Style='{StaticResource PrimaryButton}' Width='148' Height='42'/>
  </Grid>
</Grid>";

    public const string LicenseOverlay = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' Background='#520D1422'>
  <Border Width='476' Height='432' Background='#FFFFFF' BorderBrush='#E2E9F4' BorderThickness='1' CornerRadius='14'>
    <Border.Effect><DropShadowEffect BlurRadius='26' ShadowDepth='8' Direction='270' Color='#101B2D' Opacity='0.18'/></Border.Effect>
    <Grid Margin='24,22,24,20'>
      <Grid.RowDefinitions><RowDefinition Height='Auto'/><RowDefinition Height='Auto'/><RowDefinition Height='*'/><RowDefinition Height='Auto'/></Grid.RowDefinitions>
      <TextBlock x:Name='Title' FontFamily='Microsoft YaHei UI' FontSize='17' FontWeight='Bold' Foreground='#101B2D'/>
      <TextBlock x:Name='Intro' Grid.Row='1' FontFamily='Microsoft YaHei UI' FontSize='12' Foreground='#4E5D75' TextWrapping='Wrap' LineHeight='18' Margin='0,7,0,14'/>
      <Border Grid.Row='2' BorderBrush='#E2E9F4' BorderThickness='1' CornerRadius='10' Background='#F7F9FD' Padding='12,10,6,10'>
        <TextBox x:Name='LicenseText' FontFamily='Consolas, Segoe UI' FontSize='10' Foreground='#3B4A62' Background='Transparent' BorderThickness='0' IsReadOnly='True' TextWrapping='Wrap' VerticalScrollBarVisibility='Auto' HorizontalScrollBarVisibility='Disabled'>
          <TextBox.Resources>
            <Style TargetType='ScrollBar' BasedOn='{StaticResource SlimScrollBar}'/>
          </TextBox.Resources>
        </TextBox>
      </Border>
      <StackPanel Grid.Row='3' Orientation='Horizontal' HorizontalAlignment='Right' Margin='0,16,0,0'>
        <Button x:Name='CloseButton' Style='{StaticResource SecondaryButton}' Width='88' Height='38' Margin='0,0,10,0'/>
        <Button x:Name='AcceptButton' Style='{StaticResource PrimaryButton}' Width='124' Height='38'/>
      </StackPanel>
    </Grid>
  </Border>
</Grid>";
}

internal static class LumaOps
{
    public static ImageSource BrandIcon()
    {
        return LoadIconFromExe();
    }

    public static ImageSource LoadIconFromExe()
    {
        try
        {
            using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("luma_icon"))
            {
                if (s != null)
                {
                    var decoder = new System.Windows.Media.Imaging.IconBitmapDecoder(
                        s,
                        System.Windows.Media.Imaging.BitmapCreateOptions.PreservePixelFormat,
                        System.Windows.Media.Imaging.BitmapCacheOption.OnLoad);
                    System.Windows.Media.Imaging.BitmapFrame best = null;
                    int bestArea = 0;
                    foreach (var frame in decoder.Frames)
                    {
                        int area = frame.PixelWidth * frame.PixelHeight;
                        if (area > bestArea) { bestArea = area; best = frame; }
                    }
                    if (best != null) { best.Freeze(); return best; }
                }
            }
        }
        catch { }
        try
        {
            string path = Assembly.GetExecutingAssembly().Location;
            using (var icon = System.Drawing.Icon.ExtractAssociatedIcon(path))
            {
                var bmp = icon.ToBitmap();
                var ms = new MemoryStream();
                bmp.Save(ms, System.Drawing.Imaging.ImageFormat.Png);
                ms.Position = 0;
                return System.Windows.Media.Imaging.BitmapFrame.Create(ms);
            }
        }
        catch { return null; }
    }

    public static void ClearLocalSettingsSafely()
    {
        string localData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "LinkDownloadDesktop");
        if (!Directory.Exists(localData)) return;
        foreach (string file in Directory.GetFiles(localData))
        {
            try { File.Delete(file); } catch { }
        }
        foreach (string dir in Directory.GetDirectories(localData))
        {
            string name = Path.GetFileName(dir).ToLowerInvariant();
            if (name == "downloads" || name == "download" || name == "media") continue;
            try { Directory.Delete(dir, true); } catch { }
        }
    }

    public static string DefaultInstallDir()
    {
        try
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(LumaConfig.UninstallKey))
            {
                string loc = key != null ? key.GetValue("InstallLocation") as string : null;
                if (!string.IsNullOrEmpty(loc) && File.Exists(Path.Combine(loc, "unins000.exe")))
                    return Path.GetFullPath(loc).TrimEnd('\\');
            }
        }
        catch { }
        string programs = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs");
        string legacy = Path.Combine(programs, "LinkDesktop");
        if (File.Exists(Path.Combine(legacy, "runtime", "python", "pythonw.exe"))
            || File.Exists(Path.Combine(legacy, "install-manifest.txt"))) return legacy;
        string lumaRoot = Path.Combine(programs, "LumaDownloader");
        if (File.Exists(Path.Combine(lumaRoot, "install-manifest.txt"))) return lumaRoot;
        return lumaRoot;
    }

    public static string ValidatePath(string raw, out double freeGb)
    {
        freeGb = 0;
        if (string.IsNullOrWhiteSpace(raw)) return "invalid";
        string path;
        try { path = Path.GetFullPath(raw.Trim()); }
        catch { return "invalid"; }
        if (!Path.IsPathRooted(path)) return "invalid";
        string root = Path.GetPathRoot(path);
        if (string.Equals(path.TrimEnd('\\', '/'), root.TrimEnd('\\', '/'), StringComparison.OrdinalIgnoreCase)) return "invalid";
        if (path.IndexOfAny(Path.GetInvalidPathChars()) >= 0) return "invalid";
        if (!Directory.Exists(root)) return "invalid";
        try
        {
            ulong available, total, free;
            if (!LumaConfig.GetDiskFreeSpaceEx(root, out available, out total, out free)) return "invalid";
            freeGb = available / (1024.0 * 1024.0 * 1024.0);
            if (available < LumaConfig.RequiredBytes) return "low";
        }
        catch { return "invalid"; }

        string probe = path;
        while (!Directory.Exists(probe) && !string.Equals(probe, root, StringComparison.OrdinalIgnoreCase))
        {
            probe = Path.GetDirectoryName(probe);
            if (string.IsNullOrEmpty(probe)) return "invalid";
        }
        if (Directory.Exists(probe))
        {
            try
            {
                if ((File.GetAttributes(probe) & FileAttributes.ReparsePoint) != 0) return "closed";
                string test = Path.Combine(probe, "luma-write-" + Guid.NewGuid().ToString("N").Substring(0, 10) + ".tmp");
                File.WriteAllText(test, "ok");
                File.Delete(test);
            }
            catch { return "closed"; }
        }
        if (Directory.Exists(path))
        {
            try
            {
                if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return "closed";
                // Existing installation files are replaced by the kernel; folder itself must be writable.
                string test = Path.Combine(path, "luma-write-" + Guid.NewGuid().ToString("N").Substring(0, 10) + ".tmp");
                File.WriteAllText(test, "ok");
                File.Delete(test);
            }
            catch { return "closed"; }
        }
        return "ok";
    }

    public static List<Process> RunningUnder(string dir)
    {
        var found = new List<Process>();
        if (string.IsNullOrEmpty(dir)) return found;
        string prefix = Path.GetFullPath(dir).TrimEnd('\\', '/') + "\\";
        int self = Process.GetCurrentProcess().Id;
        foreach (Process p in Process.GetProcesses())
        {
            try
            {
                if (p.Id == self) continue;
                string file = p.MainModule.FileName;
                if (!string.IsNullOrEmpty(file) && file.StartsWith(prefix, StringComparison.OrdinalIgnoreCase)) found.Add(p);
                else p.Dispose();
            }
            catch { p.Dispose(); }
        }
        return found;
    }

    public static void CloseGracefully(List<Process> processes)
    {
        foreach (Process p in processes)
        {
            try { if (!p.HasExited) p.CloseMainWindow(); } catch { }
        }
        for (int i = 0; i < 20; i++)
        {
            bool alive = false;
            foreach (Process p in processes)
            {
                try { if (!p.HasExited) { alive = true; break; } } catch { }
            }
            if (!alive) break;
            Thread.Sleep(150);
        }
        foreach (Process p in processes) { try { p.Dispose(); } catch { } }
    }

    public static string ExtractPayload(string tempDir)
    {
        Directory.CreateDirectory(tempDir);
        string target = Path.Combine(tempDir, "payload.exe");
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload"))
        {
            if (s == null) throw new InvalidOperationException("Embedded kernel missing");
            using (var fs = File.Create(target)) s.CopyTo(fs);
        }
        return target;
    }

    public static string ExtractLicenseText()
    {
        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("license_text"))
        {
            if (s == null) return "";
            using (var reader = new StreamReader(s, Encoding.UTF8, true)) return reader.ReadToEnd();
        }
    }

    public static string ReadIniValue(string ini, string section, string key)
    {
        var sb = new StringBuilder(64);
        GetPrivateProfileString(section, key, "", sb, (uint)sb.Capacity, ini);
        return sb.ToString().Trim();
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern uint GetPrivateProfileString(string lpAppName, string lpKeyName, string lpDefault, StringBuilder lpReturnedString, uint nSize, string lpFileName);
}

internal sealed class ShellWindow : Window, WinForms.IWin32Window
{
    private Border _card;
    private Grid _content;
    private Grid _overlay;
    private readonly Dictionary<string, Button> _named = new Dictionary<string, Button>();
    private Image _topIcon;
    private TextBlock _topTitle;
    private Button _zhBtn, _enBtn, _minBtn, _closeBtn;
    private Grid _current;
    private string _page;
    private string _installDir = LumaOps.DefaultInstallDir();
    private string _logPath = "";
    private bool _busy = false;
    private bool _upgrade = false;
    private bool _keepData = true;
    private bool _desktopShortcut = true;
    private bool _startMenuShortcut = true;
    private bool _agreed = false;
    private bool _failed = false;
    private System.Windows.Forms.Timer _uiTimer;

    public ShellWindow(string page)
    {
        _page = page;
        Title = LumaConfig.Product;
        WindowStyle = WindowStyle.None;
        AllowsTransparency = true;
        Background = Brushes.Transparent;
        ResizeMode = ResizeMode.NoResize;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        ShowInTaskbar = true;
        SizeToContent = SizeToContent.Height;
        UseLayoutRounding = true;
        SnapsToDevicePixels = true;
        KeyDown += OnKeyDown;

        _card = new Border
        {
            Margin = new Thickness(16),
            CornerRadius = new CornerRadius(16),
            Background = Brushes.White,
            BorderBrush = (Brush)FindResource("Border"),
            BorderThickness = new Thickness(1),
            UseLayoutRounding = true,
            SnapsToDevicePixels = true,
            Effect = new DropShadowEffect { BlurRadius = 24, ShadowDepth = 6, Direction = 270, Color = Color.FromRgb(0x14, 0x1B, 0x2D), Opacity = 0.14 }
        };
        TextOptions.SetTextFormattingMode(_card, TextFormattingMode.Display);
        TextOptions.SetTextRenderingMode(_card, TextRenderingMode.ClearType);
        var layout = new Grid();
        layout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(50) });
        layout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        _card.Child = layout;

        var top = BuildTopBar();
        Grid.SetRow(top, 0);
        layout.Children.Add(top);

        _content = new Grid { VerticalAlignment = VerticalAlignment.Center };
        Grid.SetRow(_content, 1);
        layout.Children.Add(_content);

        _overlay = new Grid { Visibility = Visibility.Collapsed };
        Grid.SetRow(_overlay, 0);
        Grid.SetRowSpan(_overlay, 2);
        layout.Children.Add(_overlay);

        Content = _card;
        if (!string.IsNullOrEmpty(LumaConfig.PreviewDir)) _installDir = LumaConfig.PreviewDir;
        if (LumaConfig.IsUninstaller && string.IsNullOrEmpty(LumaConfig.PreviewDir))
        {
            string exe = Assembly.GetExecutingAssembly().Location;
            _installDir = Path.GetDirectoryName(exe);
        }
        _upgrade = LumaConfig.PreviewUpgrade;
        if (!LumaConfig.IsUninstaller && LumaConfig.Preview == "")
        {
            if (File.Exists(Path.Combine(_installDir, "luma-install.ini")) || File.Exists(Path.Combine(_installDir, "unins000.exe")))
                _upgrade = true;
        }

        ShowPage(NormalizePage(_page));
    }

    public IntPtr Handle { get { return new System.Windows.Interop.WindowInteropHelper(this).Handle; } }

    private Grid BuildTopBar()
    {
        var bar = new Grid { Margin = new Thickness(18, 2, 14, 0), Background = Brushes.Transparent };
        bar.MouseLeftButtonDown += delegate(object sender, MouseButtonEventArgs e)
        {
            if (e.OriginalSource is DependencyObject)
            {
                var cur = (DependencyObject)e.OriginalSource;
                while (cur != null)
                {
                    if (cur is Button) return;
                    cur = VisualTreeHelper.GetParent(cur);
                }
            }
            if (e.ButtonState == MouseButtonState.Pressed) { try { DragMove(); } catch { } }
        };
        bar.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var left = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        _topIcon = new Image { Width = 18, Height = 18, Margin = new Thickness(0, 0, 9, 0) };
        RenderOptions.SetBitmapScalingMode(_topIcon, BitmapScalingMode.HighQuality);
        _topIcon.Source = LumaOps.LoadIconFromExe();
        _topTitle = new TextBlock { FontFamily = new FontFamily("Microsoft YaHei UI"), FontSize = 12, Foreground = (Brush)FindResource("TextMuted"), VerticalAlignment = VerticalAlignment.Center };
        left.Children.Add(_topIcon);
        left.Children.Add(_topTitle);
        Grid.SetRow(left, 0);
        bar.Children.Add(left);

        var right = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
        var langBox = new Border { Background = (Brush)FindResource("SurfaceAlt"), BorderBrush = (Brush)FindResource("Border"), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(8), Margin = new Thickness(0, 0, 8, 0), Padding = new Thickness(2) };
        var langInner = new StackPanel { Orientation = Orientation.Horizontal };
        _zhBtn = MakeButton("LangToggle", 36, 23, OnSwitchZh);
        _enBtn = MakeButton("LangToggle", 34, 23, OnSwitchEn);
        _zhBtn.Content = LumaConfig.T("lang_zh");
        _enBtn.Content = LumaConfig.T("lang_en");
        langInner.Children.Add(_zhBtn);
        langInner.Children.Add(_enBtn);
        langBox.Child = langInner;
        right.Children.Add(langBox);

        _minBtn = MakeButton("WinButton", 30, 28, OnMinimize);
        var minLine = new System.Windows.Shapes.Path { Data = Geometry.Parse("M0,0 L10,0"), Stroke = new SolidColorBrush(Color.FromRgb(0x52, 0x61, 0x7A)), StrokeThickness = 1.25, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round };
        _minBtn.Content = minLine;
        _minBtn.ToolTip = LumaConfig.T("minimize");

        _closeBtn = MakeButton("WinCloseButton", 30, 28, OnClose);
        var closeCross = new System.Windows.Shapes.Path { Data = Geometry.Parse("M0,0 L9,9 M9,0 L0,9"), Stroke = new SolidColorBrush(Color.FromRgb(0x52, 0x61, 0x7A)), StrokeThickness = 1.25, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round };
        _closeBtn.Content = closeCross;
        _closeBtn.MouseEnter += delegate { closeCross.Stroke = new SolidColorBrush(Color.FromRgb(0xB3, 0x26, 0x1E)); };
        _closeBtn.MouseLeave += delegate { closeCross.Stroke = new SolidColorBrush(Color.FromRgb(0x52, 0x61, 0x7A)); };
        _closeBtn.ToolTip = LumaConfig.T("close");

        right.Children.Add(_minBtn);
        right.Children.Add(_closeBtn);
        Grid.SetRow(right, 0);
        bar.Children.Add(right);
        return bar;
    }

    private Button MakeButton(string style, double w, double h, RoutedEventHandler handler)
    {
        var b = new Button { Style = (Style)FindResource(style), Width = w, Height = h };
        b.Click += handler;
        return b;
    }

    private static T Parse<T>(string xaml) where T : FrameworkElement
    {
        return (T)XamlReader.Parse(xaml);
    }

    private string NormalizePage(string page)
    {
        if (string.IsNullOrEmpty(page)) return LumaConfig.IsUninstaller ? "uninstall.confirm" : "install.main";
        return page.ToLowerInvariant();
    }

    public void ShowPage(string page)
    {
        _page = NormalizePage(page);
        _content.Children.Clear();
        _named.Clear();
        Grid view;
        if (_page == "install.custom") view = Parse<Grid>(LumaViews.Custom);
        else if (_page == "install.progress" || _page == "uninstall.progress") view = Parse<Grid>(LumaViews.Progress);
        else if (_page == "install.complete" || _page == "install.upgrade" || _page == "uninstall.complete") view = Parse<Grid>(LumaViews.Complete);
        else if (_page.StartsWith("uninstall.")) view = Parse<Grid>(LumaViews.UninstallConfirm);
        else view = Parse<Grid>(LumaViews.Main);
        _current = view;
        _content.Children.Add(view);
        WirePage(view);
        ApplyLanguage();
        SetWindowSize(_page);
        if (_page == "install.license") OpenLicense();
    }

    private void SetWindowSize(string page)
    {
        // Window uses SizeToContent.Height so zh-CN / en-US and dynamic banners never clip.
        // Width includes 16px shadow margin on left and right around _card.
        Width = 556;
        if (page == "install.license") _card.MinHeight = 492;
        else _card.MinHeight = 0;
        InvalidateMeasure();
        UpdateLayout();
    }

    private void RegisterButtonsRecursive(DependencyObject root)
    {
        if (root == null) return;
        foreach (object child in LogicalTreeHelper.GetChildren(root))
        {
            var dep = child as DependencyObject;
            var btn = child as Button;
            if (btn != null) RegisterNamed(btn);
            if (dep != null) RegisterButtonsRecursive(dep);
        }
    }

    private void WirePage(Grid view)
    {
        RegisterButtonsRecursive(view);

        var icon = Find<Image>(view, "BrandIcon");
        if (icon != null) icon.Source = LumaOps.LoadIconFromExe();

        var agree = Find<CheckBox>(view, "AgreeCheck");
        if (agree != null)
        {
            agree.IsChecked = _agreed;
            agree.Checked += delegate
            {
                _agreed = true;
                Set("AgreeHint", Visibility.Collapsed);
                UpdateInstallReadyState();
            };
            agree.Unchecked += delegate
            {
                _agreed = false;
                UpdateInstallReadyState();
            };
        }
        UpdateInstallReadyState();
        var link = Find<Hyperlink>(view, "LicenseLink");
        if (link != null)
        {
            link.Click += delegate { OpenLicense(); };
        }
        var installBtn = FindButton("InstallButton");
        if (installBtn != null) installBtn.Click += OnInstallClick;
        var customBtn = FindButton("CustomButton");
        if (customBtn != null) customBtn.Click += delegate { ShowPage("install.custom"); };
        var backLink = FindButton("BackLink");
        if (backLink != null) backLink.Click += delegate { ShowPage("install.main"); };
        var backBtn = FindButton("BackButton");
        if (backBtn != null) backBtn.Click += delegate { ShowPage("install.main"); };
        var browse = FindButton("BrowseButton");
        if (browse != null) browse.Click += OnBrowseClick;
        var retry = FindButton("RetryButton");
        if (retry != null) retry.Click += delegate
        {
            if (_failed) { _failed = false; ShowPage("install.progress"); StartInstallWorker(); }
            else ShowPage(LumaConfig.IsUninstaller ? "uninstall.confirm" : "install.main");
        };
        var exitBtn = FindButton("ExitButton");
        if (exitBtn != null) exitBtn.Click += OnExitAndContinue;

        var pathBox = Find<TextBox>(view, "PathBox");
        if (pathBox != null)
        {
            pathBox.Text = _installDir;
            pathBox.ToolTip = _installDir;
            pathBox.TextChanged += delegate { _installDir = pathBox.Text; pathBox.ToolTip = _installDir; UpdateSpaceHint(); };
            UpdateSpaceHint();
        }
        var desktop = Find<CheckBox>(view, "DesktopCheck");
        if (desktop != null) { desktop.IsChecked = _desktopShortcut; desktop.Checked += delegate { _desktopShortcut = true; }; desktop.Unchecked += delegate { _desktopShortcut = false; }; }
        var startMenu = Find<CheckBox>(view, "StartMenuCheck");
        if (startMenu != null) { startMenu.IsChecked = _startMenuShortcut; startMenu.Checked += delegate { _startMenuShortcut = true; }; startMenu.Unchecked += delegate { _startMenuShortcut = false; }; }

        var keep = Find<CheckBox>(view, "KeepCheck");
        if (keep != null)
        {
            keep.IsChecked = _keepData;
            keep.Checked += delegate
            {
                _keepData = true;
                Set("ClearWarn", Visibility.Collapsed);
                UpdateUninstallButtonStyle();
            };
            keep.Unchecked += delegate
            {
                _keepData = false;
                Set("ClearWarn", Visibility.Visible);
                UpdateUninstallButtonStyle();
            };
        }
        var locVal = Find<TextBlock>(view, "LocationValue");
        if (locVal != null) locVal.ToolTip = _installDir;
        var cancelBtn = FindButton("CancelButton");
        if (cancelBtn != null) cancelBtn.Click += OnClose;
        var uninstallBtn = FindButton("UninstallButton");
        if (uninstallBtn != null) uninstallBtn.Click += OnUninstallClick;
        var primaryBtn = FindButton("PrimaryButton");
        if (primaryBtn != null) primaryBtn.Click += delegate
        {
            if (_page.StartsWith("install.") && !_page.StartsWith("install.progress")) OnOpenLuma(null, null);
            else Close();
        };
        var secondaryBtn = FindButton("SecondaryButton");
        if (secondaryBtn != null) secondaryBtn.Click += delegate { Close(); };

        if (_page == "install.progress" || _page == "uninstall.progress")
        {
            double pct = LumaConfig.Preview != "" ? LumaConfig.PreviewProgress : 0;
            SetProgress(pct, StageForPercent(pct));
            Set("Hint", LumaConfig.T("install_progress_hint"));
            if (LumaConfig.Preview != "")
            {
                var banner = Find<Border>(view, "RunningBanner");
                if (banner != null) banner.Visibility = Visibility.Collapsed;
            }
            else
            {
                CheckRunningProcess();
            }
        }
        else if (LumaConfig.IsUninstaller && _page.StartsWith("uninstall.confirm"))
        {
            var running = Find<Border>(view, "RunningBanner");
            if (running != null) running.Visibility = LumaOps.RunningUnder(_installDir).Count > 0 ? Visibility.Visible : Visibility.Collapsed;
            if (_page == "uninstall.confirm.clear")
            {
                _keepData = false;
                if (keep != null) keep.IsChecked = false;
                SetVis("ClearWarn", Visibility.Visible);
            }
            UpdateUninstallButtonStyle();
        }
    }

    private void RegisterNamed(Button b)
    {
        if (!string.IsNullOrEmpty(b.Name)) _named[b.Name] = b;
    }

    private Button FindButton(string name)
    {
        Button b;
        return _named.TryGetValue(name, out b) ? b : null;
    }

    private static T Find<T>(Grid view, string name) where T : class
    {
        return view.FindName(name) as T;
    }

    private void Set(string name, object value)
    {
        var el = _current.FindName(name) as FrameworkElement;
        if (el == null) return;
        var tb = el as TextBlock;
        if (tb != null) { tb.Text = value as string ?? ""; return; }
        var b = el as Button;
        if (b != null) { b.Content = value as string ?? ""; return; }
        var cb = el as CheckBox;
        if (cb != null && value is string) { cb.Content = (string)value; return; }
        if (value is Visibility) el.Visibility = (Visibility)value;
        else if (value is Brush) el.SetValue(FrameworkElement.TagProperty, value);
    }

    private void SetVis(string name, Visibility v)
    {
        var el = _current.FindName(name) as FrameworkElement;
        if (el != null) el.Visibility = v;
    }

    private void SetText(string name, string text)
    {
        object el = _current.FindName(name);
        var tb = el as TextBlock;
        if (tb != null) { tb.Text = text; return; }
        var run = el as Run;
        if (run != null) run.Text = text;
    }

    private void SetProgress(double pct, string stage)
    {
        var bar = _current.FindName("Bar") as ProgressBar;
        if (bar != null) bar.Value = Math.Max(0, Math.Min(100, pct));
        SetText("Percent", ((int)Math.Round(pct)).ToString(CultureInfo.InvariantCulture) + "%");
        SetText("Stage", stage);
    }

    private string StageForPercent(double pct)
    {
        if (LumaConfig.IsUninstaller)
        {
            if (pct < 55) return LumaConfig.T("uninstall_stage_files");
            if (pct < 88) return LumaConfig.T("uninstall_stage_shortcuts");
            return LumaConfig.T("uninstall_stage_finish");
        }
        if (pct < 15) return LumaConfig.T("install_stage_prepare");
        if (pct < 90) return LumaConfig.T("install_stage_write");
        return LumaConfig.T("install_stage_shortcuts");
    }

    private void ApplyLanguage()
    {
        _topTitle.Text = LumaConfig.T("brand_full");
        _zhBtn.Content = LumaConfig.T("lang_zh");
        _enBtn.Content = LumaConfig.T("lang_en");
        _zhBtn.Tag = LumaConfig.Lang == "zh-CN" ? "active" : "inactive";
        _enBtn.Tag = LumaConfig.Lang == "en-US" ? "active" : "inactive";
        _minBtn.ToolTip = LumaConfig.T("minimize");
        _closeBtn.ToolTip = LumaConfig.T("close");

        if (_page.StartsWith("uninstall.confirm"))
        {
            SetText("Title", LumaConfig.T("uninstall_title"));
            SetText("Subtitle", LumaConfig.T("uninstall_subtitle"));
            SetText("VersionLabel", LumaConfig.T("uninstall_version"));
            SetText("VersionValue", "v" + LumaConfig.Version);
            SetText("LocationLabel", LumaConfig.T("uninstall_location"));
            SetText("LocationValue", _installDir);
            var keep = Find<CheckBox>(_current, "KeepCheck");
            if (keep != null) keep.Content = LumaConfig.T("uninstall_keep");
            SetText("KeepDesc", LumaConfig.T("uninstall_keep_desc"));
            SetText("ClearWarnText", LumaConfig.T("uninstall_clear_warn"));
            SetText("RunningTitle", LumaConfig.T("uninstall_running_title"));
            SetText("RunningBody", LumaConfig.T("uninstall_running_body"));
            var cancel = FindButton("CancelButton");
            if (cancel != null) cancel.Content = LumaConfig.T("cancel");
            var ok = FindButton("UninstallButton");
            if (ok != null) ok.Content = LumaConfig.T("uninstall_primary");
            SetVis("ClearWarn", _keepData ? Visibility.Collapsed : Visibility.Visible);
        }
        else if (_page == "uninstall.progress")
        {
            SetText("Title", LumaConfig.T("uninstall_progress_title"));
            SetText("Hint", LumaConfig.T("install_progress_hint"));
            SetVis("RunningBanner", Visibility.Collapsed);
        }
        else if (_page == "uninstall.complete")
        {
            SetText("Title", LumaConfig.T("uninstall_done_title"));
            SetText("Body", _keepData ? LumaConfig.T("uninstall_done_kept") : LumaConfig.T("uninstall_done_cleared"));
            var primary = FindButton("PrimaryButton");
            if (primary != null) primary.Content = LumaConfig.T("finish");
            SetVis("SecondaryButton", Visibility.Collapsed);
        }
        else if (_page == "install.progress")
        {
            SetText("Title", LumaConfig.T("install_progress_title"));
            SetText("Hint", LumaConfig.T("install_progress_hint"));
            SetText("RunningTitle", LumaConfig.T("install_running_title"));
            SetText("RunningBody", LumaConfig.T("install_running_body"));
            var retry = FindButton("RetryButton");
            if (retry != null) retry.Content = LumaConfig.T("retry");
            var exitBtn = FindButton("ExitButton");
            if (exitBtn != null) exitBtn.Content = LumaConfig.T("install_running_exit");
        }
        else if (_page == "install.complete" || _page == "install.upgrade")
        {
            SetText("Title", _upgrade ? LumaConfig.T("install_done_upgrade") : LumaConfig.T("install_done_title"));
            SetText("Body", _upgrade ? LumaConfig.T("install_done_upgrade_body") : LumaConfig.T("install_done_body"));
            var primary = FindButton("PrimaryButton");
            if (primary != null) primary.Content = LumaConfig.T("install_open");
            var secondary = FindButton("SecondaryButton");
            if (secondary != null) secondary.Content = LumaConfig.T("finish");
        }
        else if (_page == "install.custom")
        {
            SetText("Title", LumaConfig.T("install_custom_title"));
            SetText("PathLabel", LumaConfig.T("install_field_path"));
            var browse = FindButton("BrowseButton");
            if (browse != null) browse.Content = LumaConfig.T("install_browse");
            SetText("OptionsLabel", LumaConfig.T("install_options_title"));
            var desktop = Find<CheckBox>(_current, "DesktopCheck");
            if (desktop != null) desktop.Content = LumaConfig.T("install_opt_desktop");
            var start = Find<CheckBox>(_current, "StartMenuCheck");
            if (start != null) start.Content = LumaConfig.T("install_opt_startmenu");
            var backLink = FindButton("BackLink");
            if (backLink != null) backLink.Content = "← " + LumaConfig.T("back");
            var backBtn = FindButton("BackButton");
            if (backBtn != null) backBtn.Content = LumaConfig.T("back");
            var installBtn = FindButton("InstallButton");
            if (installBtn != null) installBtn.Content = LumaConfig.T("install_primary");
            UpdateSpaceHint();
        }
        else
        {
            SetText("Title", LumaConfig.T("install_main_title"));
            SetText("Version", LumaConfig.T("version"));
            SetText("Subtitle", LumaConfig.T("install_main_subtitle"));
            SetText("PathLabel", LumaConfig.T("install_field_path"));
            var mainBrowse = FindButton("BrowseButton");
            if (mainBrowse != null) mainBrowse.Content = LumaConfig.T("install_browse");
            var mainDesktop = Find<CheckBox>(_current, "DesktopCheck");
            if (mainDesktop != null) mainDesktop.Content = LumaConfig.T("install_opt_desktop");
            var mainStart = Find<CheckBox>(_current, "StartMenuCheck");
            if (mainStart != null) mainStart.Content = LumaConfig.T("install_opt_startmenu");
            SetText("AgreePrefix", LumaConfig.T("install_agree_prefix"));
            SetText("LicenseLinkText", LumaConfig.T("install_license_link"));
            SetText("AgreeHint", LumaConfig.T("install_agree_required"));
            SetText("Footer", LumaConfig.T("tagline"));
            var installBtn = FindButton("InstallButton");
            if (installBtn != null) installBtn.Content = LumaConfig.T("install_primary");
            var customBtn = FindButton("CustomButton");
            if (customBtn != null) customBtn.Content = LumaConfig.T("install_custom");
            UpdateSpaceHint();
        }
    }

    private void UpdateSpaceHint()
    {
        double freeGb;
        string status = LumaOps.ValidatePath(_installDir, out freeGb);
        var hint = _current.FindName("SpaceHint") as TextBlock;
        var installBtn = FindButton("InstallButton");
        if (hint == null) return;
        if (status == "ok")
        {
            hint.Foreground = (Brush)FindResource("TextFaint");
            hint.Text = string.Format(CultureInfo.InvariantCulture, LumaConfig.T("install_space_format"), freeGb.ToString("0.0", CultureInfo.InvariantCulture));
        }
        else
        {
            hint.Foreground = (Brush)FindResource("Danger");
            if (status == "low") hint.Text = LumaConfig.T("install_space_low");
            else if (status == "closed") hint.Text = LumaConfig.T("install_path_closed");
            else hint.Text = LumaConfig.T("install_path_invalid");
        }
        if (installBtn != null) installBtn.IsEnabled = status == "ok";
    }

    private void OnSwitchZh(object sender, RoutedEventArgs e)
    {
        LumaConfig.Lang = "zh-CN";
        LumaConfig.SavePreferenceLanguage(LumaConfig.Lang);
        ApplyLanguage();
        ApplyOverlayLanguage();
        if (_page == "install.progress" || _page == "uninstall.progress")
            SetProgress(((ProgressBar)_current.FindName("Bar")).Value, StageForPercent(((ProgressBar)_current.FindName("Bar")).Value));
    }

    private void OnSwitchEn(object sender, RoutedEventArgs e)
    {
        LumaConfig.Lang = "en-US";
        LumaConfig.SavePreferenceLanguage(LumaConfig.Lang);
        ApplyLanguage();
        ApplyOverlayLanguage();
        if (_page == "install.progress" || _page == "uninstall.progress")
            SetProgress(((ProgressBar)_current.FindName("Bar")).Value, StageForPercent(((ProgressBar)_current.FindName("Bar")).Value));
    }

    private void OnMinimize(object sender, RoutedEventArgs e) { WindowState = WindowState.Minimized; }
    private void OnClose(object sender, RoutedEventArgs e) { if (!_busy) Close(); }

    private void OnKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Escape)
        {
            if (_overlay.Visibility == Visibility.Visible) CloseLicense();
            else if (!_busy) Close();
        }
        else if (e.Key == Key.Enter && !_busy)
        {
            if (_page == "install.main") OnInstallClick(sender, new RoutedEventArgs());
            else if (_page == "install.custom") OnInstallClick(sender, new RoutedEventArgs());
            else if (_page.StartsWith("uninstall.confirm")) OnUninstallClick(sender, new RoutedEventArgs());
        }
    }

    private void UpdateInstallReadyState()
    {
        if (_page != "install.main") return;
        var installBtn = FindButton("InstallButton");
        if (installBtn != null) installBtn.Opacity = _agreed ? 1.0 : 0.62;
        var agreeBox = _current != null ? _current.FindName("AgreeBox") as Border : null;
        if (agreeBox != null && _agreed)
            agreeBox.BorderBrush = new SolidColorBrush(Color.FromRgb(0xE2, 0xE9, 0xF4));
    }

    private void UpdateUninstallButtonStyle()
    {
        var btn = FindButton("UninstallButton");
        if (btn == null) return;
        btn.Style = (Style)FindResource(_keepData ? "PrimaryButton" : "DangerButton");
    }

    private void OpenLicense()
    {
        var overlay = Parse<Grid>(LumaViews.LicenseOverlay);
        _overlay.Children.Clear();
        _overlay.Children.Add(overlay);
        var text = overlay.FindName("LicenseText") as TextBox;
        if (text != null) text.Text = LumaOps.ExtractLicenseText();
        var close = overlay.FindName("CloseButton") as Button;
        if (close != null) close.Click += delegate { CloseLicense(); };
        var accept = overlay.FindName("AcceptButton") as Button;
        if (accept != null) accept.Click += delegate
        {
            _agreed = true;
            var agree = Find<CheckBox>(_current, "AgreeCheck");
            if (agree != null) agree.IsChecked = true;
            Set("AgreeHint", Visibility.Collapsed);
            UpdateInstallReadyState();
            CloseLicense();
        };
        _overlay.Visibility = Visibility.Visible;
        _card.MinHeight = 492;
        ApplyOverlayLanguage();
        if (accept != null) accept.Focus();
        if (LumaConfig.Preview == "install.license") _agreed = false;
    }

    private void ApplyOverlayLanguage()
    {
        if (_overlay.Visibility != Visibility.Visible) return;
        var t = _overlay.Children[0] as Grid;
        if (t == null) return;
        var title = t.FindName("Title") as TextBlock;
        var intro = t.FindName("Intro") as TextBlock;
        var close = t.FindName("CloseButton") as Button;
        var accept = t.FindName("AcceptButton") as Button;
        if (title != null) title.Text = LumaConfig.T("install_license_title");
        if (intro != null) intro.Text = LumaConfig.T("install_license_intro");
        if (close != null) close.Content = LumaConfig.T("install_license_close");
        if (accept != null) accept.Content = LumaConfig.T("install_license_accept");
    }

    private void CloseLicense()
    {
        _overlay.Visibility = Visibility.Collapsed;
        _overlay.Children.Clear();
        if (_page != "install.license") _card.MinHeight = 0;
    }

    private void OnBrowseClick(object sender, RoutedEventArgs e)
    {
        var dialog = new WinForms.FolderBrowserDialog();
        dialog.Description = LumaConfig.T("install_browse");
        dialog.ShowNewFolderButton = true;
        if (!string.IsNullOrEmpty(_installDir) && Directory.Exists(_installDir)) dialog.SelectedPath = _installDir;
        if (dialog.ShowDialog(this) == WinForms.DialogResult.OK)
        {
            _installDir = dialog.SelectedPath;
            var box = Find<TextBox>(_current, "PathBox");
            if (box != null) box.Text = _installDir;
            UpdateSpaceHint();
        }
    }

    private void CheckRunningProcess()
    {
        var processes = LumaOps.RunningUnder(_installDir);
        bool running = processes.Count > 0;
        var banner = Find<Border>(_current, "RunningBanner");
        if (banner != null) banner.Visibility = running ? Visibility.Visible : Visibility.Collapsed;
        if (running && _uiTimer == null)
        {
            _uiTimer = new System.Windows.Forms.Timer();
            _uiTimer.Interval = 300;
            _uiTimer.Tick += delegate { SetProgress(Math.Min(92, ((ProgressBar)_current.FindName("Bar")).Value + 0.3), StageForPercent(((ProgressBar)_current.FindName("Bar")).Value)); };
            _uiTimer.Start();
        }
    }

    private void OnExitAndContinue(object sender, RoutedEventArgs e)
    {
        var processes = LumaOps.RunningUnder(_installDir);
        LumaOps.CloseGracefully(processes);
        CheckRunningProcess();
        if (LumaOps.RunningUnder(_installDir).Count == 0 && _page == "install.progress")
        {
            if (_uiTimer != null) { _uiTimer.Stop(); _uiTimer = null; }
            StartInstallWorker();
        }
    }

    private void OnInstallClick(object sender, RoutedEventArgs e)
    {
        if (LumaConfig.Preview != "")
        {
            ShowPage("install.progress");
            return;
        }
        if (!_agreed)
        {
            SetVis("AgreeHint", Visibility.Visible);
            var agreeBox = _current != null ? _current.FindName("AgreeBox") as Border : null;
            if (agreeBox != null) agreeBox.BorderBrush = new SolidColorBrush(Color.FromRgb(0xE0, 0xA8, 0xA8));
            var box = Find<CheckBox>(_current, "AgreeCheck");
            if (box != null) box.Focus();
            return;
        }
        double freeGb;
        string status = LumaOps.ValidatePath(_installDir, out freeGb);
        if (status != "ok")
        {
            ShowPage("install.custom");
            return;
        }
        ShowPage("install.progress");
        if (LumaOps.RunningUnder(_installDir).Count > 0) return;
        StartInstallWorker();
    }

    private void StartInstallWorker()
    {
        if (_busy) return;
        _busy = true;
        string dir = _installDir;
        string log = Path.Combine(Path.GetTempPath(), "luma-setup-" + Guid.NewGuid().ToString("N").Substring(0, 10) + ".log");
        _logPath = log;
        string lang = LumaConfig.Lang;
        string tasks = (_desktopShortcut ? "desktopicon" : "!desktopicon") + "," + (_startMenuShortcut ? "startmenuicon" : "!startmenuicon");
        var bw = new BackgroundWorker();
        bw.DoWork += delegate(object s, DoWorkEventArgs args)
        {
            string temp = Path.Combine(Path.GetTempPath(), "luma-ui-kernel-" + Process.GetCurrentProcess().Id);
            try
            {
                string payload = LumaOps.ExtractPayload(temp);
                var psi = new ProcessStartInfo
                {
                    FileName = payload,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WorkingDirectory = temp,
                    Arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS"
                        + " /DIR=\"" + dir + "\" /MERGETASKS=" + tasks
                        + " /LOG=\"" + log + "\" /UiLang=" + lang
                        + (LumaConfig.RelaunchFlag == "1" ? " /LUMA_RELAUNCH=1" : "")
                };
                using (Process p = Process.Start(psi))
                {
                    int last = 0;
                    while (!p.WaitForExit(220))
                    {
                        long lines = 0;
                        try { if (File.Exists(log)) lines = File.ReadLines(log).LongCount(); } catch { }
                        int pct = (int)Math.Min(92, 12 + (lines * 80L) / 7000L);
                        if (pct > last) { last = pct; Dispatcher.Invoke((Action)(() => SetProgress(pct, StageForPercent(pct)))); }
                    }
                    args.Result = p.ExitCode;
                }
            }
            catch (Exception ex)
            {
                try { File.AppendAllText(log, ex.ToString()); } catch { }
                args.Result = 1;
            }
            finally
            {
                try { Directory.Delete(temp, true); } catch { }
            }
        };
        bw.RunWorkerCompleted += delegate(object s, RunWorkerCompletedEventArgs args)
        {
            _busy = false;
            if (_uiTimer != null) { _uiTimer.Stop(); _uiTimer = null; }
            int code = args.Result is int ? (int)args.Result : 1;
            if (code == 0) ShowPage(_upgrade ? "install.upgrade" : "install.complete");
            else ShowProgressFailed();
        };
        bw.RunWorkerAsync();
    }

    private void ShowProgressFailed()
    {
        _failed = true;
        SetText("Title", LumaConfig.T("install_failed_title"));
        SetText("Stage", LumaConfig.T("install_failed_body"));
        var banner = Find<Border>(_current, "RunningBanner");
        if (banner != null)
        {
            banner.Visibility = Visibility.Visible;
            SetText("RunningTitle", LumaConfig.T("install_log_hint") + ": " + _logPath);
            SetText("RunningBody", "");
            SetVis("ExitButton", Visibility.Collapsed);
        }
    }

    private void OnUninstallClick(object sender, RoutedEventArgs e)
    {
        if (LumaConfig.Preview != "")
        {
            ShowPage("uninstall.progress");
            return;
        }
        if (LumaOps.RunningUnder(_installDir).Count > 0)
        {
            SetVis("RunningBanner", Visibility.Visible);
            return;
        }
        ShowPage("uninstall.progress");
        StartUninstallWorker();
    }

    private void StartUninstallWorker()
    {
        if (_busy) return;
        _busy = true;
        string appDir = _installDir;
        string log = Path.Combine(Path.GetTempPath(), "luma-uninstall-" + Guid.NewGuid().ToString("N").Substring(0, 10) + ".log");
        bool keep = _keepData;
        var bw = new BackgroundWorker();
        bw.DoWork += delegate(object s, DoWorkEventArgs args)
        {
            string unins = Path.Combine(appDir, "unins000.exe");
            if (!File.Exists(unins)) { args.Result = 1; return; }
            var psi = new ProcessStartInfo
            {
                FileName = unins,
                UseShellExecute = false,
                CreateNoWindow = true,
                WorkingDirectory = appDir,
                Arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=\"" + log + "\""
            };
                using (Process p = Process.Start(psi))
                {
                    p.WaitForExit();
                    args.Result = p.ExitCode;
                }
                if (LumaConfig.Preview == "") Program.ScheduleSelfDelete();
        };
        bw.RunWorkerCompleted += delegate(object s, RunWorkerCompletedEventArgs args)
        {
            _busy = false;
            int code = args.Result is int ? (int)args.Result : 1;
            if (code == 0)
            {
                if (!keep && LumaConfig.Preview == "") LumaOps.ClearLocalSettingsSafely();
                _keepData = keep;
                ShowPage("uninstall.complete");
            }
            else
            {
                SetText("Title", LumaConfig.T("uninstall_failed_title"));
                SetText("Stage", LumaConfig.T("install_log_hint") + ": " + log);
            }
        };
        bw.RunWorkerAsync();
    }

    private void OnOpenLuma(object sender, RoutedEventArgs e)
    {
        if (LumaConfig.Preview == "")
        {
            try
            {
                string exe = Path.Combine(_installDir, @"runtime\python\pythonw.exe");
                if (File.Exists(exe))
                {
                    var psi = new ProcessStartInfo { FileName = exe, Arguments = "-E -s -B -m link_downloader --next-ui", WorkingDirectory = _installDir, UseShellExecute = false };
                    psi.EnvironmentVariables.Remove("PYTHONHOME");
                    psi.EnvironmentVariables.Remove("PYTHONPATH");
                    psi.EnvironmentVariables["PYTHONNOUSERSITE"] = "1";
                    Process.Start(psi);
                }
            }
            catch { }
        }
        Close();
    }
}

internal static class Program
{
    private static string ArgValue(string[] args, string prefix)
    {
        foreach (string a in args)
        {
            if (a.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                return a.Substring(prefix.Length).Trim('"');
        }
        return "";
    }

    private static bool HasArg(string[] args, string name)
    {
        foreach (string a in args)
            if (string.Equals(a, name, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    [STAThread]
    private static int Main(string[] args)
    {
        LumaConfig.EnableHighDpi();
        string langArg = ArgValue(args, "/LANG=");
        if (langArg == "") langArg = ArgValue(args, "--lang=");
        if (langArg == "en" || langArg == "en-US") LumaConfig.SilentUiLang = "en-US";
        else if (langArg == "zh" || langArg == "zh-CN") LumaConfig.SilentUiLang = "zh-CN";

        LumaConfig.Silent = HasArg(args, "/VERYSILENT") || HasArg(args, "/SILENT") || HasArg(args, "--silent") || HasArg(args, "/SUPPRESSMSGBOXES");
        // Legacy WindowsSetup.cs CLI: --silent-update <root> <menu> <relaunch>
        // Translate it to Inno Setup flags so older installed updaters still upgrade silently.
        int legacyUpdateIndex = -1;
        for (int i = 0; i < args.Length; i++)
        {
            if (string.Equals(args[i], "--silent-update", StringComparison.OrdinalIgnoreCase)) { legacyUpdateIndex = i; break; }
        }
        if (legacyUpdateIndex >= 0 && !LumaConfig.IsUninstaller)
        {
            if (legacyUpdateIndex + 3 >= args.Length) return 2;
            string legacyRoot = Path.GetFullPath(args[legacyUpdateIndex + 1].Trim('"'));
            string legacyRelaunch = args[legacyUpdateIndex + 3].Trim('"');
            LumaConfig.Silent = true;
            LumaConfig.RelaunchFlag = (legacyRelaunch == "1" || string.Equals(legacyRelaunch, "true", StringComparison.OrdinalIgnoreCase)) ? "1" : "0";
            var translated = new List<string>();
            for (int i = 0; i < args.Length; i++)
            {
                if (i == legacyUpdateIndex) { i += 3; continue; }
                translated.Add(args[i]);
            }
            translated.Add("/VERYSILENT");
            translated.Add("/SUPPRESSMSGBOXES");
            translated.Add("/NORESTART");
            translated.Add("/CLOSEAPPLICATIONS");
            translated.Add("/DIR=" + legacyRoot);
            if (LumaConfig.RelaunchFlag == "1") translated.Add("/LUMA_RELAUNCH=1");
            args = translated.ToArray();
        }
        // Legacy CLI uninstall entry: Luma-Setup.exe --uninstall
        if (!LumaConfig.IsUninstaller && HasArg(args, "--uninstall"))
        {
            return RunLegacyUninstall(args);
        }
        LumaConfig.Preview = ArgValue(args, "/PREVIEW=");
        if (LumaConfig.Preview == "") LumaConfig.Preview = ArgValue(args, "--preview=");
        LumaConfig.PreviewDir = ArgValue(args, "/PREVIEW_DIR=");
        if (LumaConfig.PreviewDir == "") LumaConfig.PreviewDir = ArgValue(args, "--preview-dir=");
        string previewLang = ArgValue(args, "/PREVIEW_LANG=");
        if (previewLang == "") previewLang = ArgValue(args, "--preview-lang=");
        string previewPct = ArgValue(args, "/PREVIEW_PROGRESS=");
        int pct;
        if (int.TryParse(previewPct, out pct)) LumaConfig.PreviewProgress = pct;
        LumaConfig.PreviewUpgrade = HasArg(args, "/PREVIEW_UPGRADE=1") || HasArg(args, "--preview-upgrade");
        LumaConfig.RelaunchFlag = ArgValue(args, "/LUMA_RELAUNCH=");

        foreach (string a in args)
        {
            string low = a.ToLowerInvariant();
            if (low.StartsWith("/preview") || low.StartsWith("--preview") || low.StartsWith("/lang=") || low.StartsWith("--lang=")) continue;
            LumaConfig.ForwardedArgs.Add(a);
        }

        if (LumaConfig.IsUninstaller)
        {
            LumaConfig.AppDir = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            LumaConfig.Lang = LumaConfig.SilentUiLang != ""
                ? LumaConfig.SilentUiLang
                : (LangHelper.PreviewLang(previewLang));
        }
        else
        {
            LumaConfig.Lang = LumaConfig.SilentUiLang != "" ? LumaConfig.SilentUiLang : (previewLang == "en-US" ? "en-US" : "zh-CN");
        }

        if (LumaConfig.Silent && LumaConfig.Preview == "")
            return RunSilent(args);

        var app = new Application();
        app.Resources.MergedDictionaries.Add((ResourceDictionary)XamlReader.Parse(LumaStyles.Xaml));
        string page = LumaConfig.Preview != "" ? LumaConfig.Preview : "";
        var window = new ShellWindow(page);
        app.Run(window);
        return 0;
    }

    private static int RunLegacyUninstall(string[] args)
    {
        string appDir = LumaOps.DefaultInstallDir();
        string modern = Path.Combine(appDir, "Luma-Uninstall.exe");
        string unins = File.Exists(modern) ? modern : Path.Combine(appDir, "unins000.exe");
        if (!File.Exists(unins)) return 2;
        var psi = new ProcessStartInfo { FileName = unins, WorkingDirectory = appDir, UseShellExecute = false };
        string forwarded = "";
        foreach (string a in args)
        {
            if (string.Equals(a, "--uninstall", StringComparison.OrdinalIgnoreCase)) continue;
            forwarded += " \"" + a.Trim('"') + "\"";
        }
        if (LumaConfig.Silent)
        {
            psi.CreateNoWindow = true;
            psi.Arguments = forwarded.TrimStart().Length > 0 ? forwarded.TrimStart() : "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART";
        }
        int code;
        using (Process p = Process.Start(psi)) { p.WaitForExit(); code = p.ExitCode; }
        if (!File.Exists(modern)) Program.ScheduleSelfDeleteFor(unins);
        return code;
    }

    internal static void ScheduleSelfDelete()
    {
        string self = Assembly.GetExecutingAssembly().Location;
        ScheduleSelfDeleteFor(self);
    }

    internal static void ScheduleSelfDeleteFor(string target)
    {
        if (string.IsNullOrEmpty(target) || !File.Exists(target)) return;
        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = "cmd.exe",
                Arguments = "/c ping 127.0.0.1 -n 3 > nul & del /f /q \"" + target + "\"",
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            Process.Start(psi);
        }
        catch { }
    }

    private static int RunSilent(string[] args)
    {
        if (LumaConfig.IsUninstaller)
        {
            string unins = Path.Combine(LumaConfig.AppDir, "unins000.exe");
            if (!File.Exists(unins)) return 2;
            var psi = new ProcessStartInfo { FileName = unins, WorkingDirectory = LumaConfig.AppDir, UseShellExecute = false, CreateNoWindow = true };
            foreach (string a in LumaConfig.ForwardedArgs)
            {
                if (string.Equals(a, "--uninstall", StringComparison.OrdinalIgnoreCase)) continue;
                psi.Arguments += " \"" + a.Trim('"') + "\"";
            }
            if (psi.Arguments.Length == 0) psi.Arguments = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART";
            int exitCode;
            using (Process p = Process.Start(psi)) { p.WaitForExit(); exitCode = p.ExitCode; }
            ScheduleSelfDelete();
            return exitCode;
        }
        string temp = Path.Combine(Path.GetTempPath(), "luma-ui-kernel-" + Process.GetCurrentProcess().Id);
        Directory.CreateDirectory(temp);
        try
        {
            string payload = LumaOps.ExtractPayload(temp);
            var psi = new ProcessStartInfo { FileName = payload, WorkingDirectory = temp, UseShellExecute = false, CreateNoWindow = true };
            string forwarded = "";
            foreach (string a in LumaConfig.ForwardedArgs)
            {
                if (string.Equals(a, "--uninstall", StringComparison.OrdinalIgnoreCase)) continue;
                forwarded += " \"" + a.Trim('"') + "\"";
            }
            if (forwarded.IndexOf("/VERYSILENT", StringComparison.OrdinalIgnoreCase) < 0
                && forwarded.IndexOf("/SILENT", StringComparison.OrdinalIgnoreCase) < 0)
                forwarded += " /VERYSILENT /SUPPRESSMSGBOXES";
            psi.Arguments = forwarded + " /UiLang=" + (LumaConfig.SilentUiLang != "" ? LumaConfig.SilentUiLang : "zh-CN");
            using (Process p = Process.Start(psi)) { p.WaitForExit(); return p.ExitCode; }
        }
        finally
        {
            try { Directory.Delete(temp, true); } catch { }
        }
    }
}

internal static class LangHelper
{
    public static string PreviewLang(string previewLang)
    {
        if (previewLang == "en-US") return "en-US";
        return LumaConfig.ReadInstalledLanguage(LumaConfig.AppDir);
    }
}
