/**
 * Live voice with Gemini – the phone microphone streams to the backend's /ws/driver socket and the agent's voice
 * plays back. Same protocol as the Voice Lab: 16 kHz PCM16 up (40 ms frames), 24 kHz PCM16 down, JSON events.
 *
 * Runs wherever Web Audio exists: the phone browser and the Android app (which hosts the web build in a WebView
 * with microphone permission). Native-only builds fall back to the scripted demo.
 */
import { API_URL } from "../config";

export type LiveEvent =
  | { type: "ready"; model: string; language: string; connect_ms: number }
  | { type: "transcript"; role: "driver" | "agent"; text: string }
  | { type: "turn_complete" | "interrupted" }
  | { type: "latency"; first_audio_ms: number }
  | { type: "tool_call"; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; name: string; ok: boolean; duration_ms?: number }
  | { type: "delivery"; delivery: { delivery_id?: string } }
  | { type: "workflow_update"; order: string; status: string; by?: string }
  | { type: "reconnecting"; attempt: number }
  | { type: "resumed"; connect_ms: number }
  | { type: "error"; code: string; message: string }
  | { type: "closed"; reason: string };

export function liveVoiceSupported(): boolean {
  const g = globalThis as unknown as { navigator?: Navigator; AudioContext?: unknown; AudioWorkletNode?: unknown };
  return !!(g.navigator?.mediaDevices?.getUserMedia && g.AudioContext && g.AudioWorkletNode);
}

const WORKLET = `class Mic extends AudioWorkletProcessor {
  constructor(){ super(); this.buf = new Int16Array(640); this.n = 0; }
  process(inputs){ const ch = inputs[0][0]; if (!ch) return true; let sum = 0;
    for (let i = 0; i < ch.length; i++){ const v = Math.max(-1, Math.min(1, ch[i])); sum += v*v;
      this.buf[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
      if (this.n === this.buf.length){ this.port.postMessage({ pcm: this.buf.buffer.slice(0), rms: Math.sqrt(sum / ch.length) }); this.n = 0; } }
    return true; } }
registerProcessor("pahunch-mic", Mic);`;

export class LiveVoice {
  private ws: WebSocket | null = null;
  private inCtx: AudioContext | null = null;
  private outCtx: AudioContext | null = null;
  private stream: MediaStream | null = null;
  private sources: AudioBufferSourceNode[] = [];
  private playHead = 0;
  muted = false;

  constructor(private onEvent: (e: LiveEvent) => void, private onLevel: (rms: number) => void, private onAgentAudio: (on: boolean) => void) {}

  async start(driverId: string, language: string): Promise<void> {
    // Both contexts are created inside the tap handler, so mobile browsers allow audio.
    this.outCtx = new AudioContext({ sampleRate: 24000 });
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.inCtx = new AudioContext({ sampleRate: 16000 });
    await this.inCtx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" })));
    const src = this.inCtx.createMediaStreamSource(this.stream);
    const node = new AudioWorkletNode(this.inCtx, "pahunch-mic");
    node.port.onmessage = ({ data }: MessageEvent<{ pcm: ArrayBuffer; rms: number }>) => {
      this.onLevel(data.rms);
      if (!this.muted && this.ws?.readyState === WebSocket.OPEN) this.ws.send(data.pcm);
    };
    src.connect(node);

    const url = `${API_URL.replace(/^http/, "ws")}/ws/driver`;
    const ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => ws.send(JSON.stringify({ type: "start", driver_id: driverId, language }));
    ws.onmessage = ({ data }) => {
      if (data instanceof ArrayBuffer) { this.play(data); return; }
      const m = JSON.parse(String(data)) as LiveEvent;
      if (m.type === "interrupted") this.flush();
      this.onEvent(m);
    };
    ws.onclose = () => this.onEvent({ type: "closed", reason: "socket closed" });
  }

  sendText(text: string): void {
    if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: "text", text }));
  }

  private play(buf: ArrayBuffer): void {
    const ctx = this.outCtx;
    if (!ctx) return;
    const pcm = new Int16Array(buf);
    const f = new Float32Array(pcm.length);
    for (let i = 0; i < pcm.length; i++) f[i] = pcm[i] / 32768;
    const b = ctx.createBuffer(1, f.length, 24000);
    b.copyToChannel(f, 0);
    const s = ctx.createBufferSource();
    s.buffer = b;
    s.connect(ctx.destination);
    const at = Math.max(ctx.currentTime + 0.02, this.playHead);
    s.start(at);
    this.playHead = at + b.duration;
    this.sources.push(s);
    this.onAgentAudio(true);
    s.onended = () => {
      this.sources = this.sources.filter((x) => x !== s);
      if (!this.sources.length) this.onAgentAudio(false);
    };
  }

  private flush(): void {
    this.sources.forEach((s) => { try { s.stop(); } catch { /* already stopped */ } });
    this.sources = [];
    this.playHead = 0;
    this.onAgentAudio(false);
  }

  stop(): void {
    try { this.ws?.send(JSON.stringify({ type: "stop" })); } catch { /* closed */ }
    this.ws?.close();
    this.ws = null;
    this.flush();
    this.stream?.getTracks().forEach((t) => t.stop());
    void this.inCtx?.close();
    void this.outCtx?.close();
    this.inCtx = this.outCtx = null;
  }
}
