/**
 * Pahunch driver app for Android. It hosts the live driver app (the same build the browser gets at /app/) in a
 * WebView, so every screen, the live Gemini voice and the realtime route updates are identical. The app asks for
 * the microphone permission natively; the WebView then grants it to the page for the voice call.
 */
import { StatusBar } from "expo-status-bar";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { ActivityIndicator, BackHandler, PermissionsAndroid, Platform, Pressable, StyleSheet, Text, View } from "react-native";
import { WebView as RNWebView } from "react-native-webview";

// react-native-webview 14's class typings don't line up with React 19's JSX types; the runtime component is fine.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const WebView = RNWebView as unknown as React.ComponentType<any>;
type Nav = { canGoBack: boolean };
type HttpErr = { nativeEvent: { statusCode: number } };

const APP_URL = "https://pahunch-htbsymumdq-uc.a.run.app/app/";

export default function App() {
  const web = useRef<{ goBack: () => void } | null>(null);
  const [canGoBack, setCanGoBack] = useState(false);
  const [failed, setFailed] = useState(false);
  const [key, setKey] = useState(0);

  useEffect(() => {
    if (Platform.OS === "android") {
      PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO, {
        title: "Microphone for voice", message: "Pahunch listens only while you talk to it, to close deliveries by voice.",
        buttonPositive: "Allow",
      }).catch(() => undefined);
    }
  }, []);

  useEffect(() => {
    const sub = BackHandler.addEventListener("hardwareBackPress", () => {
      if (canGoBack) { web.current?.goBack(); return true; }
      return false;
    });
    return () => sub.remove();
  }, [canGoBack]);

  const retry = useCallback(() => { setFailed(false); setKey((k: number) => k + 1); }, []);

  if (failed) {
    return (
      <View style={s.center}>
        <Text style={s.title}>No connection</Text>
        <Text style={s.body}>Pahunch needs the internet (4G or Wi-Fi). Check the network and try again.</Text>
        <Pressable style={s.btn} onPress={retry}><Text style={s.btnText}>Try again</Text></Pressable>
      </View>
    );
  }

  return (
    <View style={s.root}>
      <StatusBar style="light" />
      <WebView
        key={key}
        ref={web}
        source={{ uri: APP_URL }}
        style={s.web}
        javaScriptEnabled
        domStorageEnabled
        mediaPlaybackRequiresUserAction={false}
        allowsInlineMediaPlayback
        mediaCapturePermissionGrantType="grant"
        startInLoadingState
        renderLoading={() => <View style={s.center}><ActivityIndicator size="large" color="#2156E8" /><Text style={s.body}>Opening Pahunch…</Text></View>}
        onNavigationStateChange={(n: Nav) => setCanGoBack(n.canGoBack)}
        onError={() => setFailed(true)}
        onHttpError={(e: HttpErr) => { if (e.nativeEvent.statusCode >= 500) setFailed(true); }}
        setSupportMultipleWindows={false}
        originWhitelist={["https://*"]}
      />
    </View>
  );
}

const s = StyleSheet.create({
  root: { flex: 1, backgroundColor: "#101828", paddingTop: 28 },
  web: { flex: 1, backgroundColor: "#F5F7FA" },
  center: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 12, backgroundColor: "#F5F7FA" },
  title: { fontSize: 22, fontWeight: "800", color: "#101828" },
  body: { fontSize: 15, color: "#475467", textAlign: "center" },
  btn: { backgroundColor: "#2156E8", paddingHorizontal: 24, paddingVertical: 12, borderRadius: 12 },
  btnText: { color: "#fff", fontWeight: "700", fontSize: 16 },
});
