"use client";

import { useEffect, useRef, useState } from "react";

interface Recognition {
  lang: string;
  start(): void;
  stop(): void;
  abort(): void;
  onend: (() => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
}

type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};

function recognitionApi() {
  const browser = window as SpeechWindow;
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
}

export function useVoice(transcribe: (text: string) => void) {
  const [language, setLanguage] = useState("en-IN");
  const [recognition, setRecognition] = useState<boolean | null>(null);
  const [synthesis, setSynthesis] = useState(false);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState<number | null>(null);
  const [error, setError] = useState("");
  const microphone = useRef<Recognition | null>(null);
  const utterance = useRef<SpeechSynthesisUtterance | null>(null);
  useEffect(() => {
    setRecognition(Boolean(recognitionApi()));
    setSynthesis("speechSynthesis" in window && "SpeechSynthesisUtterance" in window);
    return () => {
      const active = microphone.current;
      if (active) {
        active.onend = null;
        active.onresult = null;
        active.onerror = null;
        active.abort();
      }
      if (utterance.current) {
        utterance.current.onend = null;
        utterance.current.onerror = null;
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  function stopSpeaking() {
    if (!utterance.current) return;
    utterance.current = null;
    window.speechSynthesis.cancel();
    setSpeaking(null);
  }

  function stopListening() {
    if (!microphone.current) return;
    microphone.current.stop();
  }

  function toggleMicrophone() {
    if (microphone.current) {
      stopListening();
      return;
    }
    const Api = recognitionApi();
    if (!Api) return;
    stopSpeaking();
    setError("");
    const input = new Api();
    input.lang = language;
    microphone.current = input;
    function finish() {
      if (microphone.current !== input) return;
      microphone.current = null;
      setListening(false);
    }
    input.onend = finish;
    input.onerror = ({ error: code }) => {
      if (microphone.current !== input) return;
      if (code === "not-allowed" || code === "service-not-allowed") {
        setError("Microphone access was denied. Allow it in browser settings or type below.");
      } else if (code !== "aborted") {
        setError("Speech recognition is unavailable right now. Try again or type your message.");
      }
      finish();
    };
    input.onresult = ({ results }) => {
      if (microphone.current !== input) return;
      const text = Array.from(results, (result) => result[0]?.transcript ?? "")
        .join(" ")
        .trim();
      if (text) transcribe(text);
    };
    try {
      input.start();
      setListening(true);
    } catch {
      finish();
      setError("Could not start the microphone. Check your settings or type your message.");
    }
  }

  function readAloud(index: number, text: string) {
    if (!synthesis || listening) return;
    stopSpeaking();
    const speech = new SpeechSynthesisUtterance(text);
    speech.lang = /[\u0900-\u097f]/u.test(text) ? "hi-IN" : language;
    const finish = () => {
      if (utterance.current !== speech) return;
      utterance.current = null;
      setSpeaking(null);
    };
    speech.onend = finish;
    speech.onerror = finish;
    utterance.current = speech;
    setSpeaking(index);
    window.speechSynthesis.speak(speech);
  }

  return {
    language,
    setLanguage,
    recognition,
    synthesis,
    listening,
    speaking,
    error,
    toggleMicrophone,
    stopListening,
    readAloud,
    stopSpeaking,
  };
}
