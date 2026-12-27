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
  onBar: (focus) => void ipcRenderer.on("bar", () => focus()),
  place: (id) => ipcRenderer.invoke("place", id),
  panel: (which) => ipcRenderer.invoke("panel", which),
  addPlace: (address, name) => ipcRenderer.invoke("addPlace", address, name),
  renamePlace: (id, name) => ipcRenderer.invoke("renamePlace", id, name),
  removePlace: (id) => ipcRenderer.invoke("removePlace", id),
  update: (what) => ipcRenderer.invoke("update", what),
};
contextBridge.exposeInMainWorld("app", bridge);
