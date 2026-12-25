/** Runs beside the app's own screen only. The page of the harness has no preload and no bridge. */
import { contextBridge, ipcRenderer } from "electron";
import type { Bridge } from "./view.js";

const bridge: Bridge = {
  onView: (show) => void ipcRenderer.on("view", (_, view) => show(view)),
  ready: () => ipcRenderer.invoke("ready"),
  draft: (text, example) => ipcRenderer.invoke("draft", text, example),
  firstTask: (text, example) => ipcRenderer.invoke("firstTask", text, example),
  say: (text) => ipcRenderer.invoke("say", text),
  install: (agent) => ipcRenderer.invoke("install", agent),
  signIn: (agent) => ipcRenderer.invoke("signIn", agent),
  chooseFolder: () => ipcRenderer.invoke("chooseFolder"),
  answer: (offer, yes, at) => ipcRenderer.invoke("answer", offer, yes, at),
  act: (action) => ipcRenderer.invoke("act", action),
  go: (screen) => ipcRenderer.invoke("go", screen),
  set: (name, on) => ipcRenderer.invoke("set", name, on),
  connect: (link) => ipcRenderer.invoke("connect", link),
};
contextBridge.exposeInMainWorld("app", bridge);
