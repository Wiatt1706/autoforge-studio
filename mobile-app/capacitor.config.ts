import type { CapacitorConfig } from '@capacitor/cli'

const config: CapacitorConfig = {
  appId: 'studio.autoforge.companion',
  appName: 'AutoForge 伴侣',
  webDir: '../frontend/dist',
  server: {
    // Use http scheme on Android WebView so LAN PCs (http://192.168.x.x:18765)
    // are NEVER blocked by Mixed Content, while HTTPS Cloud Relay & GitHub API work seamlessly!
    androidScheme: 'http',
    cleartext: true,
  },
  android: {
    allowMixedContent: true,
  },
  plugins: {
    LocalNotifications: {
      smallIcon: 'ic_stat_autoforge',
      iconColor: '#38BDF8',
    },
    PushNotifications: {
      presentationOptions: ['badge', 'sound', 'alert'],
    },
  },
}

export default config
