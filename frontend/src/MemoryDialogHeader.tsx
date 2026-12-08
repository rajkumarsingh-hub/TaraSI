export default function MemoryDialogHeader({ dialog }: { dialog: HTMLDialogElement }) {
  return <>
    <strong id="memoryDialogTitle">What Tara remembers</strong>
    <button className="memory-close" id="memoryClose" type="button" onClick={() => dialog.close()}>Close</button>
  </>
}
