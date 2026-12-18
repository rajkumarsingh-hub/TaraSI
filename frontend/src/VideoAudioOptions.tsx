export default function VideoAudioOptions() {
  return <>
    <label><input id="videoLipSynced" type="checkbox" onChange={(event) => {
      if (event.currentTarget.checked) {
        const narration = event.currentTarget.ownerDocument.getElementById('videoNarration')
        if (narration instanceof event.currentTarget.ownerDocument.defaultView!.HTMLInputElement) narration.checked = false
      }
    }} /> Lip-Sync</label>
    <label><input id="videoNarration" type="checkbox" onChange={(event) => {
      if (event.currentTarget.checked) {
        const lipSynced = event.currentTarget.ownerDocument.getElementById('videoLipSynced')
        if (lipSynced instanceof event.currentTarget.ownerDocument.defaultView!.HTMLInputElement) lipSynced.checked = false
      }
    }} /> Narration</label>
    <label><input id="videoAmbience" type="checkbox" /> Ambient Sound</label>
    <label title="Add a separate selectable subtitle track to the MP4."><input id="videoSubtitles" type="checkbox" /> Subtitles</label>
  </>
}
