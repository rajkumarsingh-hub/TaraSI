import type { ReactNode } from 'react'

const art: Record<string, ReactNode> = {
  storytelling: <>
    <path d="M9 17q17-5 34 5 17-10 35-5v32q-18-5-35 5Q26 44 9 49Z" fill="#aa99e1" stroke="#65529f" strokeWidth="2"/>
    <path d="M43 22v32M17 25q10-1 19 5m-19 3q10-1 19 5m15-9q10-6 19-5m-19 13q10-6 19-5" stroke="#65529f" strokeWidth="2" fill="none"/>
  </>,
  explainer: <>
    <path d="M12 13h48a5 5 0 0 1 5 5v23a5 5 0 0 1-5 5H33l-12 9v-9h-9a5 5 0 0 1-5-5V18a5 5 0 0 1 5-5Z" fill="#a496df"/>
    <path d="M18 23h35m-35 8h28m-28 8h18" stroke="#514388" strokeWidth="2.5" strokeLinecap="round"/>
  </>,
  culinary: <>
    <path d="M12 34h48q-2 17-24 17T12 34Z" fill="#d9946f" stroke="#9e604e" strokeWidth="2"/>
    <path d="M59 35h17m-57-7q-5-6 1-11m14 11q-5-6 1-14m14 14q-5-6 1-11" fill="none" stroke="#a87059" strokeWidth="3" strokeLinecap="round"/>
  </>,
  storyboard: <>
    <rect x="10" y="12" width="52" height="32" rx="4" fill="#8d79ca"/><rect x="21" y="22" width="54" height="33" rx="4" fill="#b2a0ec" stroke="#7963b0" strokeWidth="2"/>
    <path d="m27 47 13-14 10 10 9-12 11 16Z" fill="#6b65aa"/><circle cx="61" cy="29" r="4" fill="#ffd089"/>
  </>,
  educational: <>
    <path d="m6 26 37-15 37 15-37 16Z" fill="#9985d6" stroke="#6655a3" strokeWidth="2"/>
    <path d="M20 33v13q23 15 46 0V33L43 43Z" fill="#7867b4"/>
    <path d="M76 28v19" stroke="#d6964f" strokeWidth="3" strokeLinecap="round"/>
  </>,
  commercial: <>
    <path d="m12 29 41-16v39L12 36Z" fill="#ac9be2" stroke="#6655a3" strokeWidth="2"/>
    <path d="m22 39 6 15h10l-5-12m28-17 10-5m-10 13h14m-14 8 10 5" fill="none" stroke="#d69758" strokeWidth="3" strokeLinecap="round"/>
  </>,
  documentary: <>
    <rect x="9" y="20" width="47" height="30" rx="5" fill="#9985d6" stroke="#6655a3" strokeWidth="2"/>
    <circle cx="27" cy="15" r="9" fill="#b8a9ed" stroke="#6655a3" strokeWidth="2"/><circle cx="45" cy="13" r="7" fill="#b8a9ed" stroke="#6655a3" strokeWidth="2"/>
    <path d="m56 29 19-9v30l-19-9Z" fill="#7967b2"/>
  </>,
  presentation: <>
    <rect x="10" y="10" width="65" height="36" rx="3" fill="#b6a7ec" stroke="#6655a3" strokeWidth="2"/>
    <path d="M43 46v11m-13 0h26" stroke="#6655a3" strokeWidth="3" strokeLinecap="round"/>
    <path d="M21 36v-7m10 7V23m10 13V19m10 17V25" stroke="#6655a3" strokeWidth="5"/>
  </>,
}

export default function VideoStyleIcon({ name }: { name: string }) {
  return <svg viewBox="0 0 88 66" aria-hidden="true" focusable="false">{art[name]}</svg>
}
