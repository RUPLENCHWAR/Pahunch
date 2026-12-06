import { StatusBar } from "expo-status-bar";
import { StyleSheet, View } from "react-native";

import { AppStateProvider, useApp } from "./src/state/AppState";
import { ConfirmScreen } from "./src/screens/ConfirmScreen";
import { DeliveryScreen } from "./src/screens/DeliveryScreen";
import { FinalScreen } from "./src/screens/FinalScreen";
import { HomeScreen } from "./src/screens/HomeScreen";
import { SummaryScreen } from "./src/screens/SummaryScreen";
import { VoiceScreen } from "./src/screens/VoiceScreen";
import { LiveVoiceScreen } from "./src/screens/LiveVoiceScreen";
import { color } from "./src/theme";

function Router() {
  const { stack } = useApp();
  switch (stack[stack.length - 1].name) {
    case "delivery": return <DeliveryScreen />;
    case "voice": return <VoiceScreen />;
    case "live": return <LiveVoiceScreen />;
    case "summary": return <SummaryScreen />;
    case "confirm": return <ConfirmScreen />;
    case "final": return <FinalScreen />;
    default: return <HomeScreen />;
  }
}

export default function App() {
  return (
    <AppStateProvider>
      <View style={styles.root}>
        <Router />
      </View>
      <StatusBar style="light" />
    </AppStateProvider>
  );
}

const styles = StyleSheet.create({ root: { flex: 1, backgroundColor: color.surface } });
