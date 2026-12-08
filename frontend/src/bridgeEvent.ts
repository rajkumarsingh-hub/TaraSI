/** Dispatch a compatibility event using the target document's own DOM realm. */
export function dispatchBridgeEvent(target: Node, name: string, detail?: unknown): boolean {
  const document = target.nodeType === 9 ? target as Document : target.ownerDocument
  const EventConstructor = document?.defaultView?.CustomEvent || CustomEvent
  return target.dispatchEvent(new EventConstructor(name, { detail }))
}
