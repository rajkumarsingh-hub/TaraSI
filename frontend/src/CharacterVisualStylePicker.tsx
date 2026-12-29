import cartoon from './assets/video-styles/cartoon-3d.jpg'
import cinematic from './assets/video-styles/stylized-3d.png'
import realistic from './assets/video-styles/photorealistic-3d.jpg'
import comic from './assets/video-styles/comic-book.jpg'

export type CharacterVisualStyle = 'cartoon' | 'cinematic' | 'realistic' | 'comic'
const styles = [
  { id: 'cartoon', label: 'Cartoon', image: cartoon },
  { id: 'cinematic', label: 'Cinematic', image: cinematic },
  { id: 'realistic', label: 'Realistic', image: realistic },
  { id: 'comic', label: 'Comic', image: comic },
] as const

export function characterVisualStyle(profile: { storyboard_style?: unknown; video_specs?: unknown }): CharacterVisualStyle {
  const specs = profile.video_specs as Record<string, string> | undefined
  const aliases: Record<string, CharacterVisualStyle> = {
    cartoon: 'cartoon', cinematic_cartoon_3d: 'cartoon',
    cinematic: 'cinematic', cinematic_stylized_3d: 'cinematic', culinary_stylized_3d: 'cinematic',
    realistic: 'realistic', photorealistic_3d: 'realistic', culinary_photorealistic_3d: 'realistic',
    comic: 'comic', comic_book: 'comic',
  }
  return aliases[String(profile.storyboard_style || '')] || aliases[specs?.style || ''] || 'cinematic'
}

export default function CharacterVisualStylePicker({ value, onChange }: {
  value: CharacterVisualStyle; onChange: (style: CharacterVisualStyle) => void
}) {
  return <div className="cat-video-category-row" role="group" aria-label="Character visual style">
    {styles.map(style => <div className="cat-video-category-choice" key={style.id}>
      <button type="button" className="cat-video-style-choice" aria-label={`Select ${style.label}`}
        aria-pressed={value === style.id} onClick={() => onChange(style.id)}>
        <span className="cat-video-category-icon"><img src={style.image} alt="" /></span>
        <strong>{style.label}</strong>
      </button>
    </div>)}
  </div>
}
