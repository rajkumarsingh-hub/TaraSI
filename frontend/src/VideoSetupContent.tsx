import VideoLicenseControls from './VideoLicenseControls'
import VideoLocalSettings from './VideoLocalSettings'
import { VideoModelStatusList } from './VideoProjectStatus'

export default function VideoSetupContent({ mount }: { mount: HTMLElement }) {
  return <section className="studio-subpanel" id="studioSettingsContent">
    <h2 className="video-section-title">Studio Settings</h2>
    <p className="video-section-subtitle">Tara's isolated MLX runtime uses the selected local LTX model. This 24 GB Mac runs LTX‑2.5 in low-memory mode below its 32 GB recommendation; LTX‑2.5 can render synchronized audio with video.</p>
    <h3>Local video setup</h3>
    <VideoLocalSettings mount={mount} />
    <p className="video-intro">Working files must be under Tara's user data folder or a folder already granted read-write access. Video exports use the configured Videos location.</p>
    <div className="video-license">
      <h3>LTX‑2.3 model terms</h3>
      <p>For LTX‑2.3, review the <a href="https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2" rel="noreferrer">LTX‑2 Community License Agreement</a> and <a href="https://ai.google.dev/gemma/terms" rel="noreferrer">Google’s Gemma Terms of Use</a>. LTX‑2.5 has separate terms on its Model Library card. Tara does not accept either agreement for you.</p>
      <VideoLicenseControls mount={mount} />
    </div>
    <h3>Local video capabilities</h3>
    <ul className="video-models" id="videoModels"><VideoModelStatusList mount={mount.ownerDocument.getElementById('videoModels') || mount} /></ul>
  </section>
}
