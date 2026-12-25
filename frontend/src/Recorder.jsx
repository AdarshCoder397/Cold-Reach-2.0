import { ask } from "./ui";
import { useRef, useEffect, useState } from "react";

// Camera access only begins after a deliberate click. No uploads or server calls.
export default function Recorder({ body, close, say }) {
  const video = useRef(),
    stream = useRef(),
    recorder = useRef(),
    script = useRef(),
    alive = useRef(true);
  const [status, set] = useState("idle"),
    [url, preview] = useState(null),
    [speed, pace] = useState(24);
  const release = () => stream.current?.getTracks().forEach((t) => t.stop());
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      release();
    };
  }, []);
  useEffect(
    () => () => {
      if (url) URL.revokeObjectURL(url);
    },
    [url],
  );
  useEffect(() => {
    if (status !== "recording") return;
    const loop = setInterval(() => {
      script.current.scrollTop += speed / 10;
    }, 100);
    return () => clearInterval(loop);
  }, [status, speed]);
  async function start() {
    try {
      set("requesting");
      stream.current = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: true,
      });
      if (!alive.current) {
        release();
        return;
      }
      video.current.srcObject = stream.current;
      await video.current.play();
      const r = new MediaRecorder(stream.current);
      recorder.current = r;
      const parts = [];
      r.ondataavailable = (e) => {
        if (e.data.size) parts.push(e.data);
      };
      r.onstop = () => {
        release();
        if (!alive.current) return;
        preview(URL.createObjectURL(new Blob(parts, { type: r.mimeType })));
        set("done");
      };
      script.current.scrollTop = 0;
      r.start(1000);
      set("recording");
    } catch (e) {
      release();
      set("idle");
      say(
        "Recording unavailable. Check camera and microphone access or open Draft studio in a browser.",
      );
    }
  }
  const ext = recorder.current?.mimeType.includes("mp4") ? "mp4" : "webm";
  return (
    <div className="cr-prompt">
      <div className="cr-row">
        <button
          disabled={status === "requesting" || status === "recording"}
          onClick={async () => {
            if (
              !url ||
              await ask("Close the recording? Save the file first to keep it.")
            )
              close();
          }}
        >
          Close
        </button>
        {status === "idle" && (
          <button className="primary" onClick={start}>
            Record camera and voice
          </button>
        )}
        {status === "recording" && (
          <button onClick={() => recorder.current.stop()}>
            ● Stop recording
          </button>
        )}
        {url && (
          <a href={url} download={"ColdReach-" + Date.now() + "." + ext}>
            Save recording ↓
          </a>
        )}
        <label>
          Scroll speed
          <input
            type="range"
            min="0"
            max="90"
            value={speed}
            onChange={(e) => pace(+e.target.value)}
          />
        </label>
      </div>
      {url ? (
        <video src={url} controls />
      ) : (
        <video ref={video} muted playsInline hidden={status !== "recording"} />
      )}
      <article ref={script}>{body}</article>
    </div>
  );
}
