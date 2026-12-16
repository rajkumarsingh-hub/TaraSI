import { memo } from 'react'

// Stable workspace structure; interactive content is mounted by React views.
export default memo(function WorkspaceMarkup() {
  return <>

<div id={"chatJobPollerMount"} hidden={true}>
</div>

<div id={"voiceTranscriptionMount"} hidden={true}>
</div>

<div className={"shell"} id={"appShell"}>
<aside className={"settings-rail"} aria-label={"Utility navigation"}>
<button type={"button"} id={"navHome"} className={"utility-destination"} title={"Home"} aria-label={"Home"} data-main-nav={"true"} aria-current={"page"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"} aria-hidden={"true"}>
<path d={"m3 10 9-7 9 7"}>
</path>
<path d={"M5 9v11h14V9M9 20v-6h6v6"}>
</path>
</svg>
</button>
<button type={"button"} id={"navVideo"} className={"utility-destination"} title={"Video Studio"} aria-label={"Video Studio"} data-main-nav={"true"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"} aria-hidden={"true"}>
<rect x={"3"} y={"5"} width={"13"} height={"14"} rx={"2"}>
</rect>
<path d={"m16 10 5-3v10l-5-3z"}>
</path>
<path d={"M6 8h7"}>
</path>
</svg>
</button>
<button type={"button"} id={"settingsRailButton"} title={"Settings"} aria-label={"Settings"}>
<svg viewBox={"0 0 32 32"} fill={"none"} aria-hidden={"true"} xmlns={"http://www.w3.org/2000/svg"}>
<defs>
<linearGradient id={"settingsGearFace"} x1={"5"} y1={"4"} x2={"25"} y2={"28"} gradientUnits={"userSpaceOnUse"}>
<stop stopColor={"var(--icon-highlight)"}>
</stop>
<stop offset={".36"} stopColor={"var(--icon-mid)"}>
</stop>
<stop offset={"1"} stopColor={"var(--accent)"}>
</stop>
</linearGradient>
<linearGradient id={"settingsGearEdge"} x1={"0"} y1={"0"} x2={"0"} y2={"1"}>
<stop stopColor={"var(--icon-highlight)"}>
</stop>
<stop offset={".5"} stopColor={"var(--icon-mid)"}>
</stop>
<stop offset={"1"} stopColor={"var(--accent)"}>
</stop>
</linearGradient>
<filter id={"settingsGearShadow"} x={"-30%"} y={"-30%"} width={"170%"} height={"190%"}>
<feGaussianBlur stdDeviation={".8"}>
</feGaussianBlur>
</filter>
</defs>
<path d={"M11.00,11.20 L12.13,12.89 L13.22,13.15 L15.00,12.16 L16.17,12.88 L16.09,14.91 L16.82,15.77 L18.84,16.00 L19.37,17.28 L18.11,18.87 L18.20,20.00 L19.69,21.38 L19.37,22.72 L17.42,23.27 L16.82,24.23 L17.22,26.22 L16.17,27.12 L14.27,26.42 L13.22,26.85 L12.38,28.69 L11.00,28.80 L9.87,27.11 L8.78,26.85 L7.00,27.84 L5.83,27.12 L5.91,25.09 L5.18,24.23 L3.16,24.00 L2.63,22.72 L3.89,21.13 L3.80,20.00 L2.31,18.62 L2.63,17.28 L4.58,16.73 L5.18,15.77 L4.78,13.78 L5.83,12.88 L7.73,13.58 L8.78,13.15 L9.62,11.31 Z"} transform={"translate(0 1)"} fill={"var(--icon-shadow)"} opacity={".25"} filter={"url(#settingsGearShadow)"}>
</path>
<path d={"M11.00,11.20 L12.13,12.89 L13.22,13.15 L15.00,12.16 L16.17,12.88 L16.09,14.91 L16.82,15.77 L18.84,16.00 L19.37,17.28 L18.11,18.87 L18.20,20.00 L19.69,21.38 L19.37,22.72 L17.42,23.27 L16.82,24.23 L17.22,26.22 L16.17,27.12 L14.27,26.42 L13.22,26.85 L12.38,28.69 L11.00,28.80 L9.87,27.11 L8.78,26.85 L7.00,27.84 L5.83,27.12 L5.91,25.09 L5.18,24.23 L3.16,24.00 L2.63,22.72 L3.89,21.13 L3.80,20.00 L2.31,18.62 L2.63,17.28 L4.58,16.73 L5.18,15.77 L4.78,13.78 L5.83,12.88 L7.73,13.58 L8.78,13.15 L9.62,11.31 Z"} transform={"translate(0 .55)"} fill={"var(--accent)"}>
</path>
<path d={"M11.00,11.20 L12.13,12.89 L13.22,13.15 L15.00,12.16 L16.17,12.88 L16.09,14.91 L16.82,15.77 L18.84,16.00 L19.37,17.28 L18.11,18.87 L18.20,20.00 L19.69,21.38 L19.37,22.72 L17.42,23.27 L16.82,24.23 L17.22,26.22 L16.17,27.12 L14.27,26.42 L13.22,26.85 L12.38,28.69 L11.00,28.80 L9.87,27.11 L8.78,26.85 L7.00,27.84 L5.83,27.12 L5.91,25.09 L5.18,24.23 L3.16,24.00 L2.63,22.72 L3.89,21.13 L3.80,20.00 L2.31,18.62 L2.63,17.28 L4.58,16.73 L5.18,15.77 L4.78,13.78 L5.83,12.88 L7.73,13.58 L8.78,13.15 L9.62,11.31 Z"} fill={"url(#settingsGearFace)"} stroke={"url(#settingsGearEdge)"} strokeWidth={".65"}>
</path>
<circle cx={"11"} cy={"20"} r={"3.25"} fill={"var(--accent)"} opacity={".55"}>
</circle>
<circle cx={"11"} cy={"19.75"} r={"2.85"} fill={"url(#settingsGearFace)"} stroke={"var(--icon-highlight)"} strokeWidth={".45"}>
</circle>
<circle cx={"11"} cy={"19.75"} r={"1.1"} fill={"var(--icon-center)"} stroke={"var(--accent)"} strokeWidth={".55"}>
</circle>
<path d={"M7.5 14.5 A6.5 6.5 0 0 1 14.2 14.8"} stroke={"var(--icon-glint)"} strokeWidth={".8"} strokeLinecap={"round"} opacity={".85"}>
</path>
<path d={"M20.00,2.20 L21.13,3.89 L22.22,4.15 L24.00,3.16 L25.17,3.88 L25.09,5.91 L25.82,6.77 L27.84,7.00 L28.37,8.28 L27.11,9.87 L27.20,11.00 L28.69,12.38 L28.37,13.72 L26.42,14.27 L25.82,15.23 L26.22,17.22 L25.17,18.12 L23.27,17.42 L22.22,17.85 L21.38,19.69 L20.00,19.80 L18.87,18.11 L17.78,17.85 L16.00,18.84 L14.83,18.12 L14.91,16.09 L14.18,15.23 L12.16,15.00 L11.63,13.72 L12.89,12.13 L12.80,11.00 L11.31,9.62 L11.63,8.28 L13.58,7.73 L14.18,6.77 L13.78,4.78 L14.83,3.88 L16.73,4.58 L17.78,4.15 L18.62,2.31 Z"} transform={"translate(0 1)"} fill={"var(--icon-shadow)"} opacity={".25"} filter={"url(#settingsGearShadow)"}>
</path>
<path d={"M20.00,2.20 L21.13,3.89 L22.22,4.15 L24.00,3.16 L25.17,3.88 L25.09,5.91 L25.82,6.77 L27.84,7.00 L28.37,8.28 L27.11,9.87 L27.20,11.00 L28.69,12.38 L28.37,13.72 L26.42,14.27 L25.82,15.23 L26.22,17.22 L25.17,18.12 L23.27,17.42 L22.22,17.85 L21.38,19.69 L20.00,19.80 L18.87,18.11 L17.78,17.85 L16.00,18.84 L14.83,18.12 L14.91,16.09 L14.18,15.23 L12.16,15.00 L11.63,13.72 L12.89,12.13 L12.80,11.00 L11.31,9.62 L11.63,8.28 L13.58,7.73 L14.18,6.77 L13.78,4.78 L14.83,3.88 L16.73,4.58 L17.78,4.15 L18.62,2.31 Z"} transform={"translate(0 .55)"} fill={"var(--accent)"}>
</path>
<path d={"M20.00,2.20 L21.13,3.89 L22.22,4.15 L24.00,3.16 L25.17,3.88 L25.09,5.91 L25.82,6.77 L27.84,7.00 L28.37,8.28 L27.11,9.87 L27.20,11.00 L28.69,12.38 L28.37,13.72 L26.42,14.27 L25.82,15.23 L26.22,17.22 L25.17,18.12 L23.27,17.42 L22.22,17.85 L21.38,19.69 L20.00,19.80 L18.87,18.11 L17.78,17.85 L16.00,18.84 L14.83,18.12 L14.91,16.09 L14.18,15.23 L12.16,15.00 L11.63,13.72 L12.89,12.13 L12.80,11.00 L11.31,9.62 L11.63,8.28 L13.58,7.73 L14.18,6.77 L13.78,4.78 L14.83,3.88 L16.73,4.58 L17.78,4.15 L18.62,2.31 Z"} fill={"url(#settingsGearFace)"} stroke={"url(#settingsGearEdge)"} strokeWidth={".65"}>
</path>
<circle cx={"20"} cy={"11"} r={"3.25"} fill={"var(--accent)"} opacity={".55"}>
</circle>
<circle cx={"20"} cy={"10.75"} r={"2.85"} fill={"url(#settingsGearFace)"} stroke={"var(--icon-highlight)"} strokeWidth={".45"}>
</circle>
<circle cx={"20"} cy={"10.75"} r={"1.1"} fill={"var(--icon-center)"} stroke={"var(--accent)"} strokeWidth={".55"}>
</circle>
<path d={"M16.5 5.5 A6.5 6.5 0 0 1 23.2 5.8"} stroke={"var(--icon-glint)"} strokeWidth={".8"} strokeLinecap={"round"} opacity={".85"}>
</path>
</svg>
</button>
<button type={"button"} id={"studioSidebarBin"} className={"utility-destination"} data-studio-section={"bin"} aria-current={"false"} title={"Bin"} aria-label={"Bin"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"} aria-hidden={"true"}>
<path d={"M4 7h16M9 7V4h6v3m3 0-1 13H7L6 7m3 4v5m4-5v5"}>
</path>
</svg>
</button>
<button type={"button"} id={"memoryButton"} title={"Tara remembers"} aria-label={"Tara remembers"} aria-controls={"memoryDialog"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.7"} strokeLinecap={"round"} strokeLinejoin={"round"} aria-hidden={"true"}>
<path d={"M3 5.5c3.4-.8 6.4-.2 9 1.7 2.6-1.9 5.6-2.5 9-1.7v13c-3.4-.8-6.4-.2-9 1.7-2.6-1.9-5.6-2.5-9-1.7z"}>
</path>
<path d={"M12 7.2v13"}>
</path>
<path d={"m17.2 2 .7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7z"}>
</path>
</svg>
</button>
</aside>
<aside className={"sidebar"}>
<div className={"brand"}>
<img className={"brand-mark"} src={"/tara-logo.png"} alt={"Tara star logo"} />
<div className={"brand-heading"} id={"brandHeadingMount"}>
<div className={"brand-title"}>{"Tara"}</div>
<div className={"brand-caption"}>{"Your local voice assistant"}</div>
</div>
</div>
<div className={"sidebar-mode-content"} id={"chatSidebarContent"}>
<nav className={"primary-nav"} aria-label={"Chat navigation"}>
<button type={"button"} id={"navChat"} className={"new-chat"}>
<span className={"nav-icon"} aria-hidden={"true"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<path d={"M13.5 5H6.8A1.8 1.8 0 0 0 5 6.8v12.4A1.8 1.8 0 0 0 6.8 21h10.4a1.8 1.8 0 0 0 1.8-1.8v-6.7"}>
</path>
<path d={"m11 15 1-.2L20.2 6.6a2 2 0 0 0-2.8-2.8L8.2 13l-.2 2z"}>
</path>
<path d={"M14.8 6.2 18 9.4"}>
</path>
</svg>
</span>{"New Chat"}</button>
</nav>
<div className={"side-label"}>{"Conversations"}</div>
<div className={"conversation-list"} id={"conversationList"}>
</div>
</div>
<div className={"sidebar-mode-content hidden"} id={"videoSidebarContent"}>
<nav className={"primary-nav video-sidebar-actions"} aria-label={"Video studio navigation"}>
<button type={"button"} id={"videoSidebarStudio"} aria-expanded={"true"} aria-current={"page"} aria-controls={"studioSidebarSubmenu"}>
<span className={"nav-icon"} aria-hidden={"true"}>
<svg viewBox={"0 0 160 120"} fill={"none"} stroke={"currentColor"} strokeWidth={"4"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<path d={"M29 91V18a9 9 0 0 1 9-9h67a9 9 0 0 1 9 9v13M114 59v24a8 8 0 0 1-8 8H65"}>
</path>
<path d={"M114 31 145 21q5-3 5 3v54q0 6-5 3l-31-22z"}>
</path>
<path d={"M44 32h12v9q8 1 14 6l8-7 7 7-7 8q6 7 7 14h10v12H85q-1 8-7 14l7 8-8 8-8-7q-6 5-14 6v8H44v-8q-8-1-15-6l-7 7-8-8 7-8q-5-6-6-14H6V69h9q1-8 6-14l-6-8 7-7 8 6q7-5 14-6z"} fill={"var(--paper)"}>
</path>
<circle cx={"49.5"} cy={"75"} r={"13"} fill={"var(--paper)"}>
</circle>
</svg>
</span>
<span>{"Studio Settings"}</span>
</button>
<div className={"studio-sidebar-submenu"} id={"studioSidebarSubmenu"} aria-label={"Studio Settings"}>
<button type={"button"} id={"studioSidebarImages"} data-studio-section={"images"} aria-current={"false"}>{"Images"}</button>
<button type={"button"} id={"studioSidebarVideos"} data-studio-section={"videos"} aria-current={"false"}>{"Videos"}</button>
<button type={"button"} id={"studioSidebarCharacters"} data-studio-section={"characters"} aria-current={"false"}>{"Characters"}</button>
</div>
</nav>
<div className={"side-label video-conversation-label"} id={"videoConversationLabelMount"}>{"Video Library"}</div>
<div className={"conversation-list"} id={"videoConversationList"}>
</div>
</div>
<div className={"sidebar-spacer"}>
</div>
<div className={"sidebar-resize-handle"} id={"sidebarResizeHandle"} role={"slider"} tabIndex={0} aria-label={"Resize Sidebar"} aria-orientation={"horizontal"}>
</div>
</aside>
<main className={"main"}>
<header className={"topbar"}>
<div>
<div className={"top-title"} id={"workspaceTitle"}>{"Chat with Tara"}</div>
<div className={"top-sub"} id={"workspaceSubtitle"}>{"Your conversation is saved locally"}</div>
</div>
<div className={"top-right"}>
<div className={"connection"} id={"connection"}>
<span className={"green-dot"}>
</span>
<span id={"connectionText"}>{"Connecting…"}</span>
</div>
<div className={"mode-control"}>
<span>{"Reply style"}</span>
<div className={"mode-picker"} id={"responseModePicker"}>
<button className={"mode-select mode-trigger"} id={"responseModeTrigger"} type={"button"} aria-label={"Tara reply style"} aria-haspopup={"listbox"} aria-expanded={"false"}>{"Casual"}</button>
<div className={"mode-options"} id={"responseModeOptions"} role={"listbox"} aria-label={"Tara reply style options"} hidden={true}>
<button className={"mode-option"} type={"button"} role={"option"} data-value={"casual"} aria-selected={"true"}>{"Casual"}</button>
<button className={"mode-option"} type={"button"} role={"option"} data-value={"formal"} aria-selected={"false"}>{"Formal"}</button>
</div>
<select className={"mode-native"} id={"responseMode"} aria-hidden={"true"} tabIndex={-1}>
<option value={"casual"}>{"Casual"}</option>
<option value={"formal"}>{"Formal"}</option>
</select>
</div>
</div>
</div>
</header>
<aside className={"conversation-navigator hidden"} id={"conversationNavigator"} aria-label={"Conversation bookmarks"}>
<nav className={"conversation-bookmark-list"} id={"conversationBookmarkList"} aria-label={"Jump to a message pair"}>
</nav>
</aside>
<section className={"chat-scroll"} id={"chatScroll"} aria-live={"polite"}>
<div className={"welcome"} id={"welcome"}>
<img className={"brand-mark welcome-mark"} src={"/tara-logo.png"} alt={"Tara logo"} />
<h1>{"What’s on your mind?"}</h1>
<p>{"Chat, create, and connect tools from one place. Your local models and connected capabilities stay under your control."}</p>
<div className={"first-run-card"} id={"firstRunSetup"} hidden={true}>
<div>
<strong id={"firstRunTitle"}>{"Set up Tara’s first model"}</strong>
<p id={"firstRunText"}>{"Add a local text model to start chatting with Tara."}</p>
</div>
<button type={"button"} id={"firstRunButton"}>{"Explore models"}</button>
</div>
<div className={"welcome-note"}>
<span className={"green-dot"}>
</span>{" Local-first · configurable tools"}</div>
<div className={"welcome-actions"} aria-label={"Tara capabilities"}>
<button type={"button"} id={"welcomeVideo"}>
<strong>{"Video studio"}</strong>
<span>{"Plan a scene, generate video, and review the result."}</span>
</button>
<button type={"button"} id={"welcomeModels"}>
<strong>{"Model library"}</strong>
<span>{"See hardware fit and add AI capabilities when you need them."}</span>
</button>
<button type={"button"} id={"welcomeTools"}>
<strong>{"Skills & tools"}</strong>
<span>{"Connect MCP tools and manage Tara’s skills."}</span>
</button>
</div>
</div>
<div className={"messages"} id={"messages"}>
<div id={"conversationHistoryMount"} style={{"display":"contents"}}>
</div>
</div>
</section>
<div className={"composer-wrap"}>
<div className={"enrollment-reading hidden"} id={"activeEnrollmentReading"} aria-live={"polite"}>
<strong id={"activeEnrollmentTitle"}>{"Voice enrollment"}</strong>
<p id={"activeEnrollmentText"} lang={"en"} dir={"auto"}>
</p>
</div>
<div className={"composer-line"}>
<form className={"composer"} id={"composer"}>
<input id={"attachmentInput"} type={"file"} multiple={true} hidden={true} />
<div className={"attachment-menu-wrap"}>
<button className={"icon-button"} id={"attachmentButton"} type={"button"} title={"Attach"} aria-label={"Attach"} aria-haspopup={"menu"} aria-expanded={"false"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.9"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<path d={"m21.4 11.1-8.9 8.9a6 6 0 0 1-8.5-8.5l9.2-9.2a4 4 0 0 1 5.7 5.7l-9.2 9.2a2 2 0 0 1-2.8-2.8l8.5-8.5"}>
</path>
</svg>
</button>
<div className={"attachment-menu"} id={"attachmentMenu"} role={"menu"} hidden={true}>
<button className={"attachment-menu-item"} id={"attachFilesOption"} type={"button"} role={"menuitem"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<path d={"M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"}>
</path>
<path d={"M14 2v6h6M8 13h8M8 17h8"}>
</path>
</svg>
<span>{"Files"}</span>
</button>
</div>
</div>
<div className={"composer-input-mount"} id={"composerInputMount"}>
</div>
<div id={"composerSubmitBridgeMount"} hidden={true}>
</div>
<select id={"chatModelSelect"} className={"chat-model-select"} aria-label={"Chat model"} title={"Chat model"}>
</select>
<button className={"icon-button mic-button"} id={"micButton"} type={"button"} title={"Start voice typing"} aria-label={"Start voice typing"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<rect x={"9"} y={"3"} width={"6"} height={"12"} rx={"3"}>
</rect>
<path d={"M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3m-4 0h8"}>
</path>
</svg>
</button>
<button className={"icon-button send-button"} id={"sendButton"} type={"submit"} title={"Send message"} aria-label={"Send message"}>
<svg viewBox={"0 0 24 24"} fill={"currentColor"} aria-hidden={"true"}>
<path d={"M2.01 21 23 12 2.01 3 2 10l15 2-15 2z"}>
</path>
</svg>
</button>
</form>
<div className={"handsfree-stack"}>
<button className={"jump-latest hidden"} id={"jumpLatestButton"} type={"button"} title={"Jump to latest"} aria-label={"Jump to latest"}>
<svg viewBox={"0 0 24 24"} width={"20"} height={"20"} fill={"none"} stroke={"currentColor"} strokeWidth={"2"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<path d={"m6 9 6 6 6-6"}>
</path>
</svg>
</button>
<button className={"handsfree-button"} id={"handsFreeButton"} type={"button"} title={"Start hands-free conversation"} aria-label={"Start hands-free conversation"} aria-pressed={"false"}>
<svg viewBox={"0 0 24 24"} fill={"none"} stroke={"currentColor"} strokeWidth={"1.8"} strokeLinecap={"round"} strokeLinejoin={"round"}>
<rect x={"9"} y={"3"} width={"6"} height={"12"} rx={"3"}>
</rect>
<path d={"M5.5 11.5a6.5 6.5 0 0 0 13 0M3 9v6m18-6v6M12 18v3m-4 0h8"}>
</path>
</svg>
<span>{"Hands-free"}</span>
</button>
</div>
</div>
<div className={"attachment-tray"} id={"attachmentTray"} hidden={true}>
</div>
<div className={"composer-hint"} id={"composerHint"}>{"Mic: click to start/finish voice typing · Use Hands-free for continuous conversation"}</div>
</div>
</main>
</div>

<div className={"toast hidden"} id={"toast"} role={"status"}>
</div>

<div id={"confirmDialogMount"}>
</div>

<div id={"adminPasswordDialogMount"}>
</div>

<div id={"textPromptDialogMount"}>
</div>

<div id={"mediaLightboxMount"}>
</div>

<div id={"toolApprovalPromptMount"} hidden={true}>
</div>

<dialog className={"memory-dialog workspace-pane hidden"} id={"memoryDialog"} aria-label={"What Tara remembers"}>
<div className={"memory-head"}>
<strong id={"memoryDialogTitle"}>{"What Tara remembers"}</strong>
<button className={"memory-close"} id={"memoryClose"} type={"button"}>{"Close"}</button>
</div>
<div className={"memory-body"}>
<div id={"memoryComposer"}>
</div>
<div id={"memoryRecords"}>
</div>
</div>
</dialog>



<section className={"video-dialog workspace-pane hidden"} id={"videoDialog"} aria-label={"Video studio"}>
<nav className={"video-tabs"} role={"tablist"} aria-label={"Video project panes"}>
<button id={"videoUpdatedPromptTab"} type={"button"} role={"tab"} aria-selected={"false"} aria-controls={"videoUpdatedPromptPanel"} disabled={true}>{"Story plan"}</button>
<button id={"videoProjectsTab"} type={"button"} role={"tab"} aria-selected={"false"} aria-controls={"videoProjectsPanel"}>{"Saved projects "}<span className={"video-tab-count"} id={"videoProjectCount"}>{"0"}</span>
</button>
<button id={"videoSetupTab"} type={"button"} role={"tab"} aria-selected={"false"} aria-controls={"videoSetupPanel"}>{"Local Setup"}</button>
</nav>
<div className={"video-content"} id={"videoContent"}>
<div className={"video-feedback"} id={"videoSaveFeedback"} role={"status"} aria-live={"polite"}>
</div>
<section className={"video-panel"} id={"videoCreatePanel"} role={"tabpanel"} aria-label={"Edit saved video draft"} hidden={true}>
<div data-react-settings-heading={"true"} data-description-class={"video-intro"} data-description={"Start a local project manifest. Tara saves project settings and your prompt or script on this Mac."}>
</div>
<div className={"video-mode-row"} id={"videoModeControl"} role={"group"} aria-label={"Video creation mode"} data-video-mode={"script"}>
</div>
<form className={"video-form"} id={"videoProjectForm"}>
<div id={"videoProjectSubmitBridgeMount"} hidden={true}>
</div>
<label className={"wide"} id={"videoProjectNameControl"}>
</label>
<label className={"wide"} id={"videoPromptLabel"}>
<span id={"videoPromptLabelText"}>{"Script or complete video prompt"}</span>
<div id={"videoPromptInputMount"}>
</div>
</label>
<label className={"wide"} id={"videoCharacterChoiceControl"}>
</label>
<div className={"video-control-row"} id={"videoOutputControls"}>
</div>
<div className={"video-checks"} id={"videoAudioOptions"}>
</div>
<small className={"wide"} id={"videoAudioNote"}>{"Audio options follow the project type and are saved with the draft. Subtitles are saved as a separate editable track."}</small>
<div className={"video-destination"} id={"videoDestination"} data-destination-text={"Loading configured video export location…"}>{"Loading configured video export location…"}</div>
<div className={"wide"}>
<button className={"video-submit"} id={"videoCreateButton"} type={"submit"}>
<span id={"videoCreateButtonLabel"} data-button-label={"Save video draft"}>{"Save video draft"}</span>
</button>
</div>
</form>
<div className={"video-status"} id={"videoModeHint"}>
</div>
</section>
<section className={"video-panel video-review-panel"} id={"videoUpdatedPromptPanel"} role={"tabpanel"} aria-labelledby={"videoUpdatedPromptTab"} hidden={true}>
<div id={"videoStoryPlanContentMount"} data-react-video-story-plan-content={"true"}>
</div>
<div id={"videoPromptPreviewMount"} data-react-video-prompt-preview={"true"}>
</div>
<div className={"video-review-actions"} id={"videoStoryPlanActionsMount"} data-react-video-story-plan-actions={"true"}>
</div>
</section>
<section className={"video-panel"} id={"videoProjectsPanel"} role={"tabpanel"} aria-labelledby={"videoProjectsTab"} hidden={true}>
<div id={"videoProjectsHeadingMount"} data-react-studio-heading={"true"} data-title={"Saved projects"} data-subtitle={"Projects are stored locally on this Mac. Select a draft to edit it, remove one you no longer need, or update a short section of a Tara-generated video. Updates save as a new version and preserve the original."}>
</div>
<ul className={"video-project-list"} id={"videoProjects"}>
</ul>
<div className={"video-empty"} id={"videoProjectsEmpty"} role={"status"} aria-live={"polite"} hidden={true}>
<strong>{"No saved drafts yet"}</strong>{"Start a project in the Create tab. Your saved drafts will appear here."}</div>
</section>
<section className={"video-panel"} id={"videoSetupPanel"} role={"tabpanel"} aria-labelledby={"videoSetupTab"} hidden={true}>
<div id={"videoSetupContentMount"} data-react-video-setup-content={"true"}>
</div>
</section>
<section className={"video-panel"} id={"studioLibraryPanel"} hidden={true}>
<section className={"studio-subpanel"} id={"studioImagesContent"} hidden={true}>
<div id={"studioImagesHeadingMount"} data-react-studio-heading={"true"} data-title={"Images"} data-subtitle={"Images uploaded to Tara and generated by Tara are stored locally in insertion order."}>
</div>
<input id={"studioImageUpload"} type={"file"} accept={"image/png,image/jpeg,image/webp,image/gif,image/bmp,image/tiff"} multiple={true} hidden={true} />
<div className={"studio-gallery-groups"}>
<section className={"studio-gallery-group"}>
<div data-react-studio-heading={"true"} data-heading-tag={"h3"} data-title={"Uploaded"}>
</div>
<div className={"studio-gallery-grid"} id={"studioImagesUploaded"} data-react-studio-media-group={"true"} data-kind={"image"} data-source={"uploaded"}>
</div>
</section>
<section className={"studio-gallery-group"}>
<div data-react-studio-heading={"true"} data-heading-tag={"h3"} data-title={"Generated"}>
</div>
<div className={"studio-gallery-grid"} id={"studioImagesGenerated"} data-react-studio-media-group={"true"} data-kind={"image"} data-source={"generated"}>
</div>
</section>
</div>
</section>
<section className={"studio-subpanel"} id={"studioVideosContent"} hidden={true}>
<div id={"studioVideosHeadingMount"} data-react-studio-heading={"true"} data-title={"Videos"} data-subtitle={"Videos uploaded to Tara and generated by Tara are stored locally in insertion order. Portrait and landscape previews keep their original orientation."}>
</div>
<input id={"studioVideoUpload"} type={"file"} accept={"video/mp4,video/quicktime,video/webm,video/x-m4v,video/x-msvideo"} multiple={true} hidden={true} />
<div className={"studio-gallery-groups"}>
<section className={"studio-gallery-group"}>
<div data-react-studio-heading={"true"} data-heading-tag={"h3"} data-title={"Uploaded"}>
</div>
<div className={"studio-gallery-grid"} id={"studioVideosUploaded"} data-react-studio-media-group={"true"} data-kind={"video"} data-source={"uploaded"}>
</div>
</section>
<section className={"studio-gallery-group"}>
<div data-react-studio-heading={"true"} data-heading-tag={"h3"} data-title={"Generated"}>
</div>
<div className={"studio-gallery-grid"} id={"studioVideosGenerated"} data-react-studio-media-group={"true"} data-kind={"video"} data-source={"generated"}>
</div>
</section>
</div>
</section>
<section className={"studio-subpanel"} id={"studioCharactersContent"} hidden={true}>
<div id={"studioCharactersHeadingMount"} data-react-studio-heading={"true"} data-title={"Characters"} data-subtitle={"Saved character configurations for image and video generation."}>
</div>
<div className={"studio-character-grid"} id={"videoCharacterList"} data-react-video-character-gallery={"true"}>
</div>
</section>
<section className={"studio-subpanel"} id={"studioBinContent"} hidden={true}>
<div id={"studioBinHeadingMount"} data-react-studio-heading={"true"} data-title={"Temporary Bin"} data-subtitle={"Restore items to their library or permanently delete them."}>
</div>
<div id={"studioBinItems"} className={"studio-bin-list"} data-react-studio-bin={"true"}>
</div>
</section>
<section className={"studio-subpanel"} id={"videoCharacterDetailsContent"} hidden={true}>
<div id={"videoCharacterDetailsMount"} data-react-video-character-details={"true"}>
</div>
</section>
<section className={"studio-subpanel"} id={"videoCharacterFormContent"} hidden={true}>
<div id={"videoCharacterEditorMount"} data-react-video-character-editor={"true"}>
</div>
</section>
</section>
<section id={"categoryVideosPage"} className={"video-category-workspace"} hidden={true} aria-label={"Category Videos"}>
<div id={"categoryVideosPageMount"} data-react-category-videos-page={"true"}>
</div>
</section>
</div>
</section>

<section className={"memory-dialog settings-dialog workspace-pane hidden"} id={"settingsDialog"} aria-label={"Settings"}>
<nav className={"settings-tabs"} role={"tablist"} aria-label={"Settings sections"}>
<button type={"button"} role={"tab"} data-tab={"overview"} aria-selected={"true"}>{"Overview"}</button>
<button type={"button"} role={"tab"} data-tab={"models"} aria-selected={"false"}>{"AI models"}</button>
<button type={"button"} role={"tab"} data-tab={"skills"} aria-selected={"false"}>{"Skills"}</button>
<button type={"button"} role={"tab"} data-tab={"tools"} aria-selected={"false"}>{"MCP tools"}</button>
<button type={"button"} role={"tab"} data-tab={"storage"} aria-selected={"false"}>{"Save locations"}</button>
</nav>
<div className={"memory-body settings-body"}>
<section className={"settings-panel"} id={"tab-overview"} role={"tabpanel"}>
<div className={"overview-settings-layout"}>
<nav className={"overview-settings-tabs"} id={"overviewSettingsNav"} role={"tablist"} aria-orientation={"vertical"} aria-label={"Overview settings"}>
</nav>
<div className={"overview-settings-content"}>
<section className={"settings-pane"} id={"overview-panel-database-encryption"} data-settings-pane={"database-encryption"}>
<section className={"settings-section"} id={"storageProtectionSettings"}>
<p className={"settings-note"}>{"Choose whether Tara encrypts all local Memory, Video project, and Media library databases."}</p>
<div id={"storageProtectionSettingsMount"}>
</div>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-voice-library"} data-settings-pane={"voice-library"}>
<section className={"settings-section"} id={"speechOutputSettings"}>
<label>{"Speech output"}<select id={"speechOutputModeSelect"}>
<option value={"always"}>{"Speak every reply"}</option>
<option value={"voice_only"}>{"Speak only in voice conversations"}</option>
</select>
</label>
<p className={"settings-note"}>{"Tara uses the selected macOS voice. Replies are spoken aloud by default."}</p>
</section>
<div id={"voiceLibrarySettings"}>
</div>
</section>
<section className={"settings-pane"} id={"overview-panel-video-languages"} data-settings-pane={"video-languages"}>
<div id={"videoLanguagesSettings"}>
</div>
</section>
<section className={"settings-pane"} id={"overview-panel-video-rules"} data-settings-pane={"video-rules"} hidden={true}>
<div id={"videoRulesSettings"}>
</div>
</section>
<section className={"settings-pane"} id={"overview-panel-speaker-profiles"} data-settings-pane={"speaker-profiles"}>
<div className={"speaker-preferences-grid"}>
<section className={"settings-section"} id={"voiceInputModeControl"}>
<h4>{"Voice input mode"}</h4>
<label>{"Speaker matching"}<select id={"voiceInputModeSelect"} aria-label={"Voice input mode"}>
<option value={"profiles"}>{"Require an enrolled voice profile"}</option>
<option value={"open"}>{"Continue without voice profiles"}</option>
</select>
</label>
<p className={"settings-note"} id={"voiceInputModeHint"}>{"Only an admin can change this mode."}</p>
</section>
<div id={"responseLanguageSettings"}>
</div>
</div>
<section className={"settings-section"}>
<div data-react-settings-heading={"true"} data-title={"Speaker profiles"}>
</div>
<form className={"settings-form"} id={"speakerModelForm"}>
</form>
<ul className={"settings-list"} id={"speakerProfilesList"}>
</ul>
<div className={"enrollment-card"}>
<div id={"startEnrollmentMount"} data-label={"＋ Start voice enrollment"}>
</div>
<div className={"enrollment-flow hidden"} id={"enrollmentFlow"}>
<div className={"output-directory-grid"} id={"enrollmentSelectorsMount"} data-state={"{\"profiles\":[],\"languages\":[],\"profileId\":\"\",\"language\":\"en\",\"profileDisabled\":false,\"languageDisabled\":false}"}>
</div>
<div className={"enrollment-prompt"} id={"enrollmentPrompt"} data-react-speaker-prompt={"true"} lang={"en"} dir={"auto"}>
</div>
<p className={"settings-note"} id={"enrollHint"} data-react-speaker-hint={"true"} role={"status"} aria-live={"polite"}>{"Read three samples. Tara saves voice embeddings locally and discards recordings."}</p>
<button className={"profile-start-button"} id={"startRecordingButton"} type={"button"}>
<span id={"startRecordingButtonLabelMount"} data-ui-state={"{\"label\":\"Start Recording\",\"disabled\":false,\"blocked\":false,\"ariaDisabled\":false,\"title\":\"\",\"hidden\":false,\"starting\":false,\"recording\":false}"}>
</span>
</button>
<div className={"profile-name-after hidden"} id={"profileNameAfter"}>
<div id={"profileNameAfterMount"} data-state={"{\"label\":\"Save profile\",\"showProfileName\":true,\"showInitialAdmin\":false,\"showAdminPassword\":false,\"explanation\":\"All three samples are recorded. Save the voice profile and its admin authorization together.\"}"}>
</div>
</div>
</div>
</div>
<div className={"profile-admin"} id={"profileAdminControls"}>
<div data-react-settings-heading={"true"} data-heading-tag={"h4"} data-title={"Admin controls"}>
</div>
<div id={"adminTargetProfileMount"} data-profile-state={"{\"options\":[],\"selected\":\"\"}"}>
</div>
<div id={"profileAdminActionsMount"} data-react-profile-admin-actions={"true"}>
</div>
<div data-react-settings-heading={"true"} data-description={"Each language enrollment belongs to this speaker profile. Admin actions require the admin password."}>
</div>
<form id={"changeAdminPasswordForm"} className={"settings-form admin-password-change"}>
</form>
</div>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-appearance"} data-settings-pane={"appearance"}>
<section className={"settings-section"} id={"appearanceSettings"}>
<div id={"appearanceSettingsMount"} data-react-appearance-settings={"true"}>
</div>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-chat-context"} data-settings-pane={"chat-context"}>
<section className={"settings-section"} id={"chatContextSettings"}>
<p className={"settings-note"}>{"Choose how much context Tara can use and how many prior turns from this conversation to include. Context choices adapt to the active model’s declared limit."}</p>
<div className={"output-directory-grid"}>
<label>{"Context window"}<select id={"contextWindowSelect"}>
<option value={"8192"}>{"8K tokens"}</option>
<option value={"16384"}>{"16K tokens"}</option>
<option value={"32768"}>{"32K tokens"}</option>
<option value={"65536"}>{"64K tokens"}</option>
<option value={"131072"}>{"128K tokens"}</option>
<option value={"262144"}>{"256K tokens"}</option>
</select>
</label>
<label>{"Conversation history"}<select id={"conversationHistorySelect"}>
<option value={"all"}>{"All prior turns"}</option>
<option value={"24"}>{"Last 24 turns"}</option>
<option value={"12"}>{"Last 12 turns"}</option>
<option value={"6"}>{"Last 6 turns"}</option>
</select>
</label>
</div>
<small className={"settings-note"} id={"contextWindowModelSupport"}>
</small>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-software-readiness"} data-settings-pane={"software-readiness"}>
<section className={"settings-section"} id={"voiceReadinessSettings"}>
<p className={"settings-note"}>{"Tara checks the software and model files used by each capability. Select an item to see setup steps. The copy button copies those steps whether the item is ready or missing."}</p>
<div className={"readiness-list"} id={"readinessList"}>
</div>
<p className={"settings-note"} id={"readinessSummary"}>{"Checking capability readiness…"}</p>
<p className={"settings-note installation-path-note"} id={"installationPathNote"}>{"Finding Tara’s installation location…"}</p>
<button className={"memory-close"} type={"button"} id={"openProfilesTab"}>{"Open speaker profiles"}</button>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-web-access"} data-settings-pane={"web-access"}>
<section className={"settings-section"}>
<div data-react-settings-heading={"true"} data-title={"Web access permissions"} data-description={"Choose the HTTP and HTTPS access for Tara’s web search, page reading, and web app requests."}>
</div>
<ul className={"settings-list"} id={"approvalList"}>
</ul>
</section>
</section>
<section className={"settings-pane"} id={"overview-panel-hardware"} data-settings-pane={"hardware"} hidden={true}>
<section className={"settings-section"} id={"hardwareDetectionSettings"}>
</section>
</section>
</div>
</div>
</section>
<section className={"settings-panel hidden"} id={"tab-models"} role={"tabpanel"}>
<div data-react-settings-heading={"true"} data-heading-tag={"h2"} data-title={"Model library"} data-description={"Choose what Tara can do. Tara checks this machine before allowing a model download and keeps model runtimes separate from the app."}>
</div>
<div className={"model-setup-progress"} id={"modelSetupProgress"} role={"status"} aria-live={"polite"} hidden={true}>
</div>
<div data-react-settings-heading={"true"} data-title-id={"recommendedChatModelsHeading"} data-title={"Recommended chat models"} data-description={"Curated chat models, including Qwen4 when it is available for this device. These recommendations are separate from the searchable, popularity-ranked catalog below."}>
</div>
<div className={"model-setup-grid"} id={"modelSetupGrid"} aria-live={"polite"}>
</div>
<p className={"settings-note"} id={"modelSetupMachine"} aria-live={"polite"}>
</p>
<div data-react-settings-heading={"true"} data-title={"Installed local chat models"} data-description={"Remove a model only after switching Tara to another model and waiting for Ollama to unload it. Removal deletes its local model files from Ollama."}>
</div>
<div id={"installedChatModels"} aria-live={"polite"}>
</div>
<div data-react-settings-heading={"true"} data-title={"AI models by capability"} data-description={"Choose a compatible installed model for each capability. A video workflow may use the video model, its text encoder, and its upscaler together. Models that need an adapter Tara does not have are listed with that status."}>
</div>
<div id={"modelCapabilityList"} aria-live={"polite"}>
</div>
<div className={"model-review-threshold"} id={"modelReviewThreshold"}>
<label htmlFor={"videoReviewApprovalPercent"}>{"Frame approval percentage (0–100)"}<input type={"number"} id={"videoReviewApprovalPercent"} min={"0"} max={"100"} step={"1"} defaultValue={"95"} />
</label>
<label htmlFor={"videoReviewMaxIterations"}>{"Maximum versions (1–3)"}<input type={"number"} id={"videoReviewMaxIterations"} min={"1"} max={"3"} step={"1"} defaultValue={"3"} />
</label>
<button className={"memory-close"} id={"saveVideoReviewApproval"} type={"button"}>{"Save review settings"}</button>
<small>{"Each version is scored once. A version passes when continuity and estimated prompt match both meet the frame approval percentage. Failed sections use the best available version after the limit. Prompt match is a model estimate, not a calibrated accuracy guarantee."}</small>
</div>
<p className={"settings-note"} id={"modelCapabilityFeedback"} aria-live={"polite"}>
</p>
<div className={"model-capability-actions"} id={"modelCapabilityActions"}>
</div>
<div data-react-settings-heading={"true"} data-title={"Detected model catalog"} data-title-margin-top={"22px"}>
</div>
<ul className={"settings-list"} id={"aiModelInventory"}>
</ul>
<section className={"settings-section"} id={"monthlyModelDiscovery"}>
<div data-react-settings-heading={"true"} data-title={"Open model catalog"} data-title-margin-top={"24px"} data-description={"Popular permissively licensed models from Hugging Face, sorted by downloads. Tara checks whether a GGUF quant can run locally; compatible GGUF models can be downloaded directly to llama.cpp or through Ollama."}>
</div>
<div className={"catalog-controls"} id={"modelCatalogFilters"}>
</div>
<div id={"modelDiscoveryControls"}>
</div>
<div data-react-settings-heading={"true"} data-description-class={"catalog-footnote"} data-description={"Only open, non-gated models with a recognized permissive license are shown. Pull counts indicate popularity, not quality. GGUF repositories support llama.cpp and Ollama; other models link to their model cards for review. Install sizes and memory estimates are approximate."}>
</div>
<div className={"model-catalog-grid"} id={"modelDiscoveryCandidates"} aria-live={"polite"}>
</div>
</section>
</section>
<section className={"settings-panel hidden"} id={"tab-skills"} role={"tabpanel"}>
<div data-react-settings-heading={"true"} data-title={"Skills library"} data-description={"These are prompt-guided model abilities or tool-backed workflows, not fine-tuning. Switch capabilities on or off. Downloaded skills are plain text, start disabled, and never execute code."}>
</div>
<ul className={"settings-list"} id={"skillsList"}>
</ul>
<form className={"settings-form"} id={"downloadSkillForm"}>
</form>
</section>
<section className={"settings-panel hidden"} id={"tab-storage"} role={"tabpanel"}>
<div data-react-settings-heading={"true"} data-title={"Save locations"} data-description={"Choose a default folder for each file type. Leave a location blank to save downloads to your system Downloads folder. Configured folders must be inside a folder Tara has read-write access to. A path requested in chat overrides these defaults."}>
</div>
<form id={"outputDirectoriesForm"}>
</form>
</section>
<section className={"settings-panel hidden"} id={"tab-tools"} role={"tabpanel"}>
<div data-react-settings-heading={"true"} data-title={"Connected MCP tools"} data-description={"Tara can choose tools from connected public HTTPS MCP servers. Each call shows its destination and exact arguments for approval. Server responses are treated as untrusted data."}>
</div>
<ul className={"settings-list"} id={"mcpServersList"}>
</ul>
<form className={"settings-form"} id={"mcpServerForm"}>
</form>
</section>
</div>
</section>







  </>
})
