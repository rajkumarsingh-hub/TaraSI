import { lazy, Suspense, useEffect, useState } from 'react'
import WorkspaceMarkup from './WorkspaceMarkup'
import { startWorkspaceController } from './workspaceController'
import './workspace.css'
import { createWorkspacePortals, WorkspacePortals, type WorkspaceRoot as Root } from './WorkspacePortals'
import GlobalToast from './GlobalToast'
import ConfirmDialog from './ConfirmDialog'
import AdminPasswordDialog from './AdminPasswordDialog'
import TextPromptDialog from './TextPromptDialog'
import ModelStatusText from './ModelStatusText'
import ChatModelPicker from './ChatModelPicker'
import AttachmentMenu from './AttachmentMenu'
import AttachmentTray from './AttachmentTray'
import VoiceHint from './VoiceHint'
import WelcomeScreen from './WelcomeScreen'
import WorkspaceTopbar from './WorkspaceTopbar'
import { ConversationListErrorBoundary } from './ConversationList'
import ChatSidebarContent from './ChatSidebarContent'
import MicButtonContent from './MicButtonContent'
import HandsFreeButtonContent from './HandsFreeButtonContent'
import SendButtonContent from './SendButtonContent'
import SettingsTabs from './SettingsTabs'
import OperationLogManager from './OperationLogManager'
import OverviewSettingsTabs from './OverviewSettingsTabs'
import AdminPasswordChange from './AdminPasswordChange'
import AppearanceSettings from './AppearanceSettings'
import VideoStudioTabs from './VideoStudioTabs'
import VoiceInputMode from './VoiceInputMode'
import SpeechOutputMode from './SpeechOutputMode'
import ChatContextSettings from './ChatContextSettings'
import ApprovalSettings from './ApprovalSettings'
import VoiceReadinessSettings from './VoiceReadinessSettings'
import ReviewThresholdSettings from './ReviewThresholdSettings'
import ModelCapabilityActions from './ModelCapabilityActions'
import VoiceLibrary from './VoiceLibrary'
import VideoLanguages from './VideoLanguages'
import SpeakerModelSettings from './SpeakerModelSettings'
import SpeakerProfileList from './SpeakerProfileList'
import AdminProfileTarget from './AdminProfileTarget'
import SkillList from './SkillList'
import SkillDownloadForm from './SkillDownloadForm'
import OutputDirectoriesForm from './OutputDirectoriesForm'
import McpServerForm from './McpServerForm'
import McpServerList from './McpServerList'
import ModelCatalogFilters from './ModelCatalogFilters'
import ModelDiscoveryControls from './ModelDiscoveryControls'
import ModelInventory from './ModelInventory'
import ModelActivity from './ModelActivity'
import ModelCapabilitySettings from './ModelCapabilitySettings'
import InstalledModelList from './InstalledModelList'
import ModelSetupProgress from './ModelSetupProgress'
import RecommendedChatModels from './RecommendedChatModels'
import ModelDiscoveryCandidates from './ModelDiscoveryCandidates'
import MessageToolbar from './MessageToolbar'
import MessageWorkProgress from './MessageWorkProgress'
import ConversationBookmarks, { type ConversationBookmark } from './ConversationBookmarks'
import MemoryComposer from './MemoryComposer'
import MemoryRecords, { type MemoryData } from './MemoryRecords'
import ResponseLanguageInfo from './ResponseLanguageInfo'
import UserMessageBubble from './UserMessageBubble'
import ComposerInput from './ComposerInput'
import MessageSpeaker from './MessageSpeaker'
import MessageTimestamp from './MessageTimestamp'
import VideoSetupContent from './VideoSetupContent'
import VideoMediaGroup from './VideoMediaGroup'
import VideoStudioBin from './VideoStudioBin'
import VideoCharacterGallery from './VideoCharacterGallery'
import VideoStudioSectionHeading from './VideoStudioSectionHeading'
import SettingsSectionHeading from './SettingsSectionHeading'
import { SpeakerEnrollmentHint, SpeakerEnrollmentPrompt } from './SpeakerEnrollmentCopy'
import ProfileAdminActions from './ProfileAdminActions'
import SpeakerEnrollmentToggle from './SpeakerEnrollmentToggle'
import SpeakerEnrollmentSelectors, { type EnrollmentSelectorState } from './SpeakerEnrollmentSelectors'
import ProfileNameAfter, { type ProfileNameAfterState } from './ProfileNameAfter'
import SpeakerRecordingLabel from './SpeakerRecordingLabel'
import VideoModeSelector from './VideoModeSelector'
import VideoModeCopy from './VideoModeCopy'
import VideoDestination from './VideoDestination'
import VideoOutputControls from './VideoOutputControls'
import VideoAudioOptions from './VideoAudioOptions'
import BrandHeading from './BrandHeading'
import VideoSidebarContent from './VideoSidebarContent'
import UtilityNavigationIcon from './UtilityNavigationIcon'
import SettingsRailIcon from './SettingsRailIcon'
import JumpLatestIcon from './JumpLatestIcon'
import MemoryDialogHeader from './MemoryDialogHeader'
import VideoCharacterChoices from './VideoCharacterChoices'
import VideoProjectName from './VideoProjectName'
import VideoPromptInput from './VideoPromptInput'
import VideoCreateButtonLabel from './VideoCreateButtonLabel'
import VideoPromptPreview from './VideoPromptPreview'
import VideoStoryPlanActions from './VideoStoryPlanActions'
import VideoProjectFormSubmit from './VideoProjectFormSubmit'
import VideoProjectText from './VideoProjectText'
import VideoProjectLiveStatus from './VideoProjectLiveStatus'
import VideoProjectSubtitleEditor from './VideoProjectSubtitleEditor'
import VideoProjectSectionUpdate from './VideoProjectSectionUpdate'
import VideoProjectDeleteConfirmation from './VideoProjectDeleteConfirmation'
import VideoProjectDeleteButton from './VideoProjectDeleteButton'
import VideoProjectCancel from './VideoProjectCancel'
import VideoProjectGenerate from './VideoProjectGenerate'
import VideoProjectSelect from './VideoProjectSelect'
import { VideoStoryPlanContent } from './VideoStoryPlanList'
import { VideoProjectsEmptyState } from './VideoProjectStatus'
import './App.css'
import MediaLightbox from './MediaLightbox'
import MessageAttachments from './MessageAttachments'
import VideoFeedback from './VideoFeedback'
import AssistantReply from './AssistantReply'
import AssistantAvatar from './AssistantAvatar'
import ConversationHistory from './ConversationHistory'
import VideoProjectsList from './VideoProjectsList'
import ChatJobPoller from './ChatJobPoller'
import ComposerSubmitBridge from './ComposerSubmitBridge'
import VoiceTranscriptionBridge from './VoiceTranscriptionBridge'
import StorageProtectionSettings, { StorageProtectionGate } from './StorageProtection'
import PipelineQueue from './PipelineQueue'
import { LoadingState } from './StateViews'

// Heavy screens are code-split: each mounts in its own root (forest-of-roots),
// so a lazy chunk + Suspense fallback per root is safe. The mount points are
// in initially-hidden studio pages, and chunks are local files in the Tauri
// bundle, so the fallback is at most a brief loading note. Screens that other
// statically-imported components also import stay in the main chunk.
const NewVideoPage = lazy(() => import('./NewVideoPage'))
const ImageStudio = lazy(() => import('./ImageStudio'))
const VideoCharacterDetails = lazy(() =>
  import('./VideoCharacterScreens').then((module) => ({ default: module.VideoCharacterDetails })))
const VideoCharacterEditor = lazy(() =>
  import('./VideoCharacterScreens').then((module) => ({ default: module.VideoCharacterEditor })))

// React owns the workspace document. Views attach to stable workspace slots.
function App() {
  const [portals] = useState(createWorkspacePortals)
  useEffect(() => {
    const { createRoot } = portals
    let stopController: () => void = () => {}

    let globalToastRoot: Root | undefined
    let confirmDialogRoot: Root | undefined
    let adminPasswordDialogRoot: Root | undefined
    let textPromptDialogRoot: Root | undefined
    let mediaLightboxRoot: Root | undefined
    let videoFeedbackRoot: Root | undefined
    let pipelineQueueRoot: Root | undefined
    let pipelineQueueElement: HTMLElement | undefined
    let brandHeadingRoot: Root | undefined
    let videoSidebarContentRoot: Root | undefined
    let imageStudioRoot: Root | undefined
    let chatModelPickerRoot: Root | undefined
    let attachmentMenuRoot: Root | undefined
    let attachmentTrayRoot: Root | undefined
    let voiceHintRoot: Root | undefined
    let welcomeRoot: Root | undefined
    let workspaceTopbarRoot: Root | undefined
    let conversationListRoot: Root | undefined
    let mountedChatSidebarContent: HTMLElement | null = null
    let micButtonRoot: Root | undefined
    let handsFreeButtonRoot: Root | undefined
    let sendButtonRoot: Root | undefined
    let jumpLatestButtonRoot: Root | undefined
    let settingsTabsRoot: Root | undefined
    let operationLogManagerRoot: Root | undefined
    let overviewSettingsTabsRoot: Root | undefined
    let adminPasswordChangeRoot: Root | undefined
    let appearanceSettingsRoot: Root | undefined
    let videoStudioTabsRoot: Root | undefined
    let voiceInputModeRoot: Root | undefined
    let speechOutputModeRoot: Root | undefined
    let chatContextSettingsRoot: Root | undefined
    let approvalSettingsRoot: Root | undefined
    let voiceReadinessSettingsRoot: Root | undefined
    let reviewThresholdSettingsRoot: Root | undefined
    let speakerEnrollmentPromptRoot: Root | undefined
    let speakerEnrollmentHintRoot: Root | undefined
    let profileAdminActionsRoot: Root | undefined
    let speakerEnrollmentToggleRoot: Root | undefined
    let speakerEnrollmentSelectorsRoot: Root | undefined
    let profileNameAfterRoot: Root | undefined
    let speakerRecordingLabelRoot: Root | undefined
    let voiceLibraryRoot: Root | undefined
    let videoLanguagesRoot: Root | undefined
    let speakerModelSettingsRoot: Root | undefined
    let speakerProfileListRoot: Root | undefined
    let adminProfileTargetRoot: Root | undefined
    let skillListRoot: Root | undefined
    let skillDownloadFormRoot: Root | undefined
    let outputDirectoriesFormRoot: Root | undefined
    let mcpServerFormRoot: Root | undefined
    let mcpServerListRoot: Root | undefined
    let modelCatalogFiltersRoot: Root | undefined
    let modelDiscoveryControlsRoot: Root | undefined
    let modelActivityRoot: Root | undefined
    let modelInventoryRoot: Root | undefined
    let modelCapabilityRoot: Root | undefined
    let modelCapabilityActionsRoot: Root | undefined
    let installedModelListRoot: Root | undefined
    let modelSetupProgressRoot: Root | undefined
    let recommendedChatModelsRoot: Root | undefined
    let modelDiscoveryCandidatesRoot: Root | undefined
    let modelSetupMachineStatusRoot: Root | undefined
    let modelCapabilityFeedbackRoot: Root | undefined
    let conversationBookmarksRoot: Root | undefined
    let memoryHeaderRoot: Root | undefined
    let memoryComposerRoot: Root | undefined
    let memoryRecordsRoot: Root | undefined
    let responseLanguageInfoRoot: Root | undefined
    let composerInputRoot: Root | undefined
    let composerSubmitBridgeRoot: Root | undefined
    let chatJobPollerRoot: Root | undefined
    let voiceTranscriptionRoot: Root | undefined
    let storageProtectionRoot: Root | undefined
    let storageProtectionGateRoot: Root | undefined
    let storageProtectionGateElement: HTMLElement | null = null
    let conversationHistoryRoot: Root | undefined
    let videoProjectsListRoot: Root | undefined
    let videoProjectSubmitBridgeRoot: Root | undefined
    let videoSetupContentRoot: Root | undefined
    let videoModeSelectorRoot: Root | undefined
    let newVideoPageRoot: Root | undefined
    let videoModeLabelRoot: Root | undefined
    let videoModeHintRoot: Root | undefined
    let videoDestinationRoot: Root | undefined
    let videoOutputControlsRoot: Root | undefined
    let videoAudioOptionsRoot: Root | undefined
    let videoAudioNoteRoot: Root | undefined
    let videoCharacterChoicesRoot: Root | undefined
    let videoProjectNameRoot: Root | undefined
    let videoPromptInputRoot: Root | undefined
    let videoCreateButtonLabelRoot: Root | undefined
    let videoPromptPreviewRoot: Root | undefined
    let videoStoryPlanActionsRoot: Root | undefined
    let videoStoryPlanContentRoot: Root | undefined
    let videoProjectsEmptyRoot: Root | undefined
    let messageToolbarObserver: MutationObserver | undefined
    let videoProjectLabelsObserver: MutationObserver | undefined
    const messageToolbarRoots = new Map<HTMLElement, Root>()
    const assistantAvatarRoots = new Map<HTMLElement, Root>()
    const messageSpeakerRoots = new Map<HTMLElement, Root>()
    const messageTimestampRoots = new Map<HTMLTimeElement, Root>()
    const messageWorkRoots = new Map<HTMLElement, Root>()
    const userMessageRoots = new Map<HTMLElement, Root>()
    const messageAttachmentRoots = new Map<HTMLElement, Root>()
    const assistantReplyRoots = new Map<HTMLElement, Root>()
    const videoProjectLabelRoots = new Map<HTMLElement, Root>()
    const videoProjectStatusRoots = new Map<HTMLElement, Root>()
    const videoProjectSubtitleRoots = new Map<HTMLElement, Root>()
    const videoProjectSectionUpdateRoots = new Map<HTMLElement, Root>()
    const videoProjectHistoryRoots = new Map<HTMLElement, Root>()
    const videoProjectDeleteConfirmRoots = new Map<HTMLElement, Root>()
    const videoProjectCancelRoots = new Map<HTMLButtonElement, Root>()
    const videoProjectGenerateRoots = new Map<HTMLButtonElement, Root>()
    const videoProjectSelectRoots = new Map<HTMLButtonElement, Root>()
    const videoProjectDeleteButtonRoots = new Map<HTMLButtonElement, Root>()
    const studioMediaGroupRoots = new Map<HTMLElement, Root>()
    let studioBinRoot: Root | undefined
    let videoCharacterGalleryRoot: Root | undefined
    let videoCharacterDetailsRoot: Root | undefined
    let videoCharacterEditorRoot: Root | undefined
    const settingsSectionHeadingRoots = new Map<HTMLElement, Root>()
    const studioLibraryHeadingRoots = new Map<HTMLElement, Root>()
    const utilityNavigationIconRoots = new Map<HTMLElement, Root>()
    const mountStatus = () => {
      const workspaceDocument = document
      const connection = workspaceDocument?.getElementById('connection')
      if (!workspaceDocument || !connection) return

      if (storageProtectionGateElement?.ownerDocument !== workspaceDocument) {
        storageProtectionGateRoot?.unmount()
        storageProtectionGateElement?.remove()
        storageProtectionGateElement = null
        storageProtectionGateRoot = undefined
      }

      const storageSettings = workspaceDocument.getElementById('storageProtectionSettingsMount')
      if (storageSettings) {
        storageProtectionRoot?.unmount()
        storageProtectionRoot = createRoot(storageSettings)
        storageProtectionRoot.render(<StorageProtectionSettings mount={storageSettings} />)
      }
      if (!storageProtectionGateElement) {
        storageProtectionGateElement = workspaceDocument.createElement('div')
        storageProtectionGateElement.id = 'storageProtectionGateMount'
        workspaceDocument.body.append(storageProtectionGateElement)
        storageProtectionGateRoot = createRoot(storageProtectionGateElement)
      }
      storageProtectionGateRoot?.render(<StorageProtectionGate mount={storageProtectionGateElement} />)

      const toast = workspaceDocument.getElementById('toast')
      if (toast) {
        globalToastRoot?.unmount()
        globalToastRoot = createRoot(toast)
        globalToastRoot.render(<GlobalToast mount={toast} />)
      }
      if (!pipelineQueueElement || pipelineQueueElement.ownerDocument !== workspaceDocument) {
        pipelineQueueRoot?.unmount()
        pipelineQueueElement?.remove()
        pipelineQueueElement = workspaceDocument.createElement('div')
        pipelineQueueElement.id = 'pipelineQueueMount'
        workspaceDocument.body.append(pipelineQueueElement)
        pipelineQueueRoot = createRoot(pipelineQueueElement)
        pipelineQueueRoot.render(<PipelineQueue />)
      }
      const confirmDialog = workspaceDocument.getElementById('confirmDialogMount')
      if (confirmDialog) {
        confirmDialogRoot?.unmount()
        confirmDialogRoot = createRoot(confirmDialog)
        confirmDialogRoot.render(<ConfirmDialog mount={confirmDialog} />)
      }
      const adminPasswordDialog = workspaceDocument.getElementById('adminPasswordDialogMount')
      if (adminPasswordDialog) {
        adminPasswordDialogRoot?.unmount()
        adminPasswordDialogRoot = createRoot(adminPasswordDialog)
        adminPasswordDialogRoot.render(<AdminPasswordDialog mount={adminPasswordDialog} />)
      }
      const textPromptDialog = workspaceDocument.getElementById('textPromptDialogMount')
      if (textPromptDialog) {
        textPromptDialogRoot?.unmount()
        textPromptDialogRoot = createRoot(textPromptDialog)
        textPromptDialogRoot.render(<TextPromptDialog mount={textPromptDialog} />)
      }
      const mediaLightbox = workspaceDocument.getElementById('mediaLightboxMount')
      if (mediaLightbox) {
        mediaLightboxRoot?.unmount()
        mediaLightboxRoot = createRoot(mediaLightbox)
        mediaLightboxRoot.render(<MediaLightbox mount={mediaLightbox} />)
      }
      const videoFeedback = workspaceDocument.getElementById('videoSaveFeedback')
      if (videoFeedback) {
        videoFeedbackRoot?.unmount()
        videoFeedback.dataset.reactVideoFeedback = 'true'
        videoFeedbackRoot = createRoot(videoFeedback)
        videoFeedbackRoot.render(<VideoFeedback mount={videoFeedback} />)
      }
      const chatJobPoller = workspaceDocument.getElementById('chatJobPollerMount')
      if (chatJobPoller) {
        chatJobPollerRoot?.unmount()
        chatJobPollerRoot = createRoot(chatJobPoller)
        chatJobPollerRoot.render(<ChatJobPoller mount={chatJobPoller} />)
      }
      const voiceTranscription = workspaceDocument.getElementById('voiceTranscriptionMount')
      if (voiceTranscription) {
        voiceTranscriptionRoot?.unmount()
        voiceTranscriptionRoot = createRoot(voiceTranscription)
        voiceTranscriptionRoot.render(<VoiceTranscriptionBridge mount={voiceTranscription} />)
      }
      const settingsTabs = workspaceDocument.querySelector<HTMLElement>('.settings-tabs[role="tablist"]')
      if (settingsTabs) {
        settingsTabsRoot?.unmount()
        const selectedTab = settingsTabs.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.dataset.tab
        const validTabs = ['overview', 'models', 'skills', 'tools', 'storage', 'operations']
        const initialTab = validTabs.includes(selectedTab || '') ? selectedTab as 'overview' | 'models' | 'skills' | 'tools' | 'storage' : 'overview'
        settingsTabsRoot = createRoot(settingsTabs)
        settingsTabsRoot.render(<SettingsTabs nav={settingsTabs} initialTab={initialTab} />)
      }
      const operationLogManager = workspaceDocument.getElementById('operationLogManagerMount')
      if (operationLogManager) {
        operationLogManagerRoot?.unmount()
        operationLogManagerRoot = createRoot(operationLogManager)
        operationLogManagerRoot.render(<OperationLogManager />)
      }
      const overviewSettingsNav = workspaceDocument.getElementById('overviewSettingsNav')
      if (overviewSettingsNav) {
        overviewSettingsTabsRoot?.unmount()
        overviewSettingsTabsRoot = createRoot(overviewSettingsNav)
        overviewSettingsTabsRoot.render(<OverviewSettingsTabs nav={overviewSettingsNav} />)
      }
      const modelSetupMachineStatus = workspaceDocument.getElementById('modelSetupMachine')
      if (modelSetupMachineStatus) {
        modelSetupMachineStatusRoot?.unmount()
        modelSetupMachineStatusRoot = createRoot(modelSetupMachineStatus)
        modelSetupMachineStatusRoot.render(<ModelStatusText mount={modelSetupMachineStatus} />)
      }
      const modelCapabilityFeedback = workspaceDocument.getElementById('modelCapabilityFeedback')
      if (modelCapabilityFeedback) {
        modelCapabilityFeedbackRoot?.unmount()
        modelCapabilityFeedbackRoot = createRoot(modelCapabilityFeedback)
        modelCapabilityFeedbackRoot.render(<ModelStatusText mount={modelCapabilityFeedback} />)
      }

      const conversationBookmarkList = workspaceDocument.getElementById('conversationBookmarkList')
      if (conversationBookmarkList) {
        const navigator = workspaceDocument.getElementById('conversationNavigator')
        let initialItems: ConversationBookmark[] = []
        try {
          const parsed = JSON.parse(conversationBookmarkList.dataset.bookmarkState || '{}')
          if (Array.isArray(parsed.items)) initialItems = parsed.items
        } catch { /* wait for the conversation navigator to publish its state */ }
        conversationBookmarkList.dataset.reactConversationBookmarks = 'true'
        conversationBookmarksRoot?.unmount()
        conversationBookmarksRoot = createRoot(conversationBookmarkList)
        if (navigator) conversationBookmarksRoot.render(<ConversationBookmarks mount={conversationBookmarkList} navigator={navigator} initialItems={initialItems} />)
      }

      const memoryHeader = workspaceDocument.querySelector<HTMLElement>('#memoryDialog .memory-head')
      const memoryDialog = workspaceDocument.getElementById('memoryDialog')
      if (memoryHeader && memoryDialog instanceof workspaceDocument.defaultView!.HTMLDialogElement) {
        memoryHeaderRoot?.unmount()
        memoryHeaderRoot = createRoot(memoryHeader)
        memoryHeaderRoot.render(<MemoryDialogHeader dialog={memoryDialog} />)
      }
      const memoryComposer = workspaceDocument.getElementById('memoryComposer')
      if (memoryComposer) {
        memoryComposerRoot?.unmount()
        memoryComposerRoot = createRoot(memoryComposer)
        memoryComposerRoot.render(<MemoryComposer mount={memoryComposer} />)
      }

      const memoryRecords = workspaceDocument.getElementById('memoryRecords')
      if (memoryRecords) {
        let initialData: MemoryData = {facts:[],recent_actions:[]}
        try {
          const parsed = JSON.parse(memoryRecords.dataset.memoryState || '{}')
          if (Array.isArray(parsed.facts) && Array.isArray(parsed.recent_actions)) initialData = parsed
        } catch { /* wait for the memory API */ }
        memoryRecordsRoot?.unmount()
        memoryRecordsRoot = createRoot(memoryRecords)
        memoryRecordsRoot.render(<MemoryRecords mount={memoryRecords} initialData={initialData} />)
      }

      const responseLanguageSettings = workspaceDocument.getElementById('responseLanguageSettings')
      if (responseLanguageSettings) {
        responseLanguageInfoRoot?.unmount()
        responseLanguageInfoRoot = createRoot(responseLanguageSettings)
        responseLanguageInfoRoot.render(<ResponseLanguageInfo />)
      }

      const composerInput = workspaceDocument.getElementById('composerInputMount')
      if (composerInput) {
        composerInputRoot?.unmount()
        composerInputRoot = createRoot(composerInput)
        composerInputRoot.render(<ComposerInput mount={composerInput} />)
      }
      const composerSubmitBridge = workspaceDocument.getElementById('composerSubmitBridgeMount')
      if (composerSubmitBridge) {
        composerSubmitBridge.dataset.reactComposerSubmit = 'true'
        composerSubmitBridgeRoot?.unmount()
        composerSubmitBridgeRoot = createRoot(composerSubmitBridge)
        composerSubmitBridgeRoot.render(<ComposerSubmitBridge mount={composerSubmitBridge} />)
      }
      const videoProjectSubmitBridge = workspaceDocument.getElementById('videoProjectSubmitBridgeMount')
      if (videoProjectSubmitBridge) {
        videoProjectSubmitBridge.dataset.reactVideoProjectSubmit = 'true'
        videoProjectSubmitBridgeRoot?.unmount()
        videoProjectSubmitBridgeRoot = createRoot(videoProjectSubmitBridge)
        videoProjectSubmitBridgeRoot.render(<VideoProjectFormSubmit mount={videoProjectSubmitBridge} />)
      }

      const videoStudioTabs = workspaceDocument.querySelector<HTMLElement>('.video-tabs[role="tablist"]')
      if (videoStudioTabs) {
        const selectedVideoTab = videoStudioTabs.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')?.id
        const initialVideoTab = selectedVideoTab === 'videoUpdatedPromptTab' ? 'prompt'
          : selectedVideoTab === 'videoProjectsTab' ? 'projects'
            : selectedVideoTab === 'videoSetupTab' ? 'setup' : 'projects'
        videoStudioTabsRoot?.unmount()
        videoStudioTabsRoot = createRoot(videoStudioTabs)
        videoStudioTabsRoot.render(<VideoStudioTabs nav={videoStudioTabs} projectList={workspaceDocument.getElementById('videoProjects')} initialTab={initialVideoTab} />)
      }

      const videoSetupContent = workspaceDocument.getElementById('videoSetupContentMount')
      if (videoSetupContent) {
        videoSetupContentRoot?.unmount()
        videoSetupContentRoot = createRoot(videoSetupContent)
        videoSetupContentRoot.render(<VideoSetupContent mount={videoSetupContent} />)
      }

      const videoModeControl = workspaceDocument.getElementById('videoModeControl')
      const newVideoPageMount = workspaceDocument.getElementById('newVideoPageMount')
      if (newVideoPageMount) {
        newVideoPageRoot?.unmount()
        newVideoPageRoot = createRoot(newVideoPageMount)
        newVideoPageRoot.render(<Suspense fallback={<LoadingState message="Loading New Video…" />}><NewVideoPage mount={newVideoPageMount} /></Suspense>)
      }
      if (videoModeControl) {
        videoModeSelectorRoot?.unmount()
        videoModeSelectorRoot = createRoot(videoModeControl)
        videoModeSelectorRoot.render(<VideoModeSelector
          mount={videoModeControl}
          initialMode={videoModeControl.dataset.videoMode === 'prompt' ? 'prompt' : 'script'}
        />)
        const videoModeLabel = workspaceDocument.getElementById('videoPromptLabelText')
        if (videoModeLabel) {
          videoModeLabelRoot?.unmount()
          videoModeLabelRoot = createRoot(videoModeLabel)
          videoModeLabelRoot.render(<VideoModeCopy modeControl={videoModeControl} kind="label" />)
        }
        const videoModeHint = workspaceDocument.getElementById('videoModeHint')
        if (videoModeHint) {
          videoModeHintRoot?.unmount()
          videoModeHintRoot = createRoot(videoModeHint)
          videoModeHintRoot.render(<VideoModeCopy modeControl={videoModeControl} kind="hint" />)
        }
      }

      const videoDestination = workspaceDocument.getElementById('videoDestination')
      if (videoDestination) {
        videoDestination.dataset.reactVideoDestination = 'true'
        videoDestinationRoot?.unmount()
        videoDestinationRoot = createRoot(videoDestination)
        videoDestinationRoot.render(<VideoDestination mount={videoDestination} />)
      }

      const videoOutputControls = workspaceDocument.getElementById('videoOutputControls')
      if (videoOutputControls) {
        videoOutputControlsRoot?.unmount()
        videoOutputControlsRoot = createRoot(videoOutputControls)
        videoOutputControlsRoot.render(<VideoOutputControls />)
      }

      const videoAudioOptions = workspaceDocument.getElementById('videoAudioOptions')
      if (videoAudioOptions) {
        videoAudioOptionsRoot?.unmount()
        videoAudioOptionsRoot = createRoot(videoAudioOptions)
        videoAudioOptionsRoot.render(<VideoAudioOptions />)
      }
      const videoAudioNote = workspaceDocument.getElementById('videoAudioNote')
      if (videoAudioNote) {
        videoAudioNoteRoot?.unmount()
        videoAudioNoteRoot = createRoot(videoAudioNote)
        videoAudioNoteRoot.render('Audio options follow the project type and are saved with the draft. Subtitles are saved as a separate editable track.')
      }

      const videoCharacterChoiceControl = workspaceDocument.getElementById('videoCharacterChoiceControl')
      if (videoCharacterChoiceControl) {
        videoCharacterChoiceControl.dataset.reactVideoCharacterChoices = 'true'
        videoCharacterChoicesRoot?.unmount()
        videoCharacterChoicesRoot = createRoot(videoCharacterChoiceControl)
        videoCharacterChoicesRoot.render(<VideoCharacterChoices mount={videoCharacterChoiceControl} />)
      }

      const videoProjectNameControl = workspaceDocument.getElementById('videoProjectNameControl')
      if (videoProjectNameControl) {
        videoProjectNameRoot?.unmount()
        videoProjectNameRoot = createRoot(videoProjectNameControl)
        videoProjectNameRoot.render(<VideoProjectName mount={videoProjectNameControl} />)
      }

      const videoPromptInputMount = workspaceDocument.getElementById('videoPromptInputMount')
      if (videoPromptInputMount) {
        videoPromptInputRoot?.unmount()
        videoPromptInputRoot = createRoot(videoPromptInputMount)
        videoPromptInputRoot.render(<VideoPromptInput mount={videoPromptInputMount} />)
      }

      const videoCreateButtonLabel = workspaceDocument.getElementById('videoCreateButtonLabel')
      if (videoCreateButtonLabel) {
        videoCreateButtonLabelRoot?.unmount()
        videoCreateButtonLabelRoot = createRoot(videoCreateButtonLabel)
        videoCreateButtonLabelRoot.render(<VideoCreateButtonLabel mount={videoCreateButtonLabel} />)
      }

      const videoPromptPreviewMount = workspaceDocument.getElementById('videoPromptPreviewMount')
      if (videoPromptPreviewMount) {
        videoPromptPreviewRoot?.unmount()
        videoPromptPreviewRoot = createRoot(videoPromptPreviewMount)
        videoPromptPreviewRoot.render(<VideoPromptPreview mount={videoPromptPreviewMount} />)
      }

      const videoStoryPlanActions = workspaceDocument.getElementById('videoStoryPlanActionsMount')
      if (videoStoryPlanActions) {
        videoStoryPlanActionsRoot?.unmount()
        videoStoryPlanActionsRoot = createRoot(videoStoryPlanActions)
        videoStoryPlanActionsRoot.render(<VideoStoryPlanActions mount={videoStoryPlanActions} />)
      }

      const videoStoryPlanContent = workspaceDocument.getElementById('videoStoryPlanContentMount')
      if (videoStoryPlanContent) {
        videoStoryPlanContentRoot?.unmount()
        videoStoryPlanContentRoot = createRoot(videoStoryPlanContent)
        videoStoryPlanContentRoot.render(<VideoStoryPlanContent mount={videoStoryPlanContent} />)
      }
      const videoProjectsEmpty = workspaceDocument.getElementById('videoProjectsEmpty')
      if (videoProjectsEmpty) {
        videoProjectsEmptyRoot?.unmount()
        videoProjectsEmptyRoot = createRoot(videoProjectsEmpty)
        videoProjectsEmptyRoot.render(<VideoProjectsEmptyState mount={videoProjectsEmpty} />)
      }

      workspaceDocument.querySelectorAll<HTMLElement>('[data-react-studio-media-group="true"]').forEach((mount) => {
        const root = createRoot(mount)
        studioMediaGroupRoots.set(mount, root)
        root.render(<VideoMediaGroup mount={mount} />)
      })
      const studioBin = workspaceDocument.getElementById('studioBinItems')
      if (studioBin) {
        studioBinRoot?.unmount()
        studioBinRoot = createRoot(studioBin)
        studioBinRoot.render(<VideoStudioBin mount={studioBin} />)
      }
      const videoCharacterGallery = workspaceDocument.getElementById('videoCharacterList')
      if (videoCharacterGallery) {
        videoCharacterGalleryRoot?.unmount()
        videoCharacterGalleryRoot = createRoot(videoCharacterGallery)
        videoCharacterGalleryRoot.render(<VideoCharacterGallery mount={videoCharacterGallery} />)
      }
      const videoCharacterDetails = workspaceDocument.getElementById('videoCharacterDetailsMount')
      if (videoCharacterDetails) {
        videoCharacterDetailsRoot = createRoot(videoCharacterDetails)
        videoCharacterDetailsRoot.render(<Suspense fallback={<LoadingState message="Loading character…" />}><VideoCharacterDetails mount={videoCharacterDetails} /></Suspense>)
      }
      const videoCharacterEditor = workspaceDocument.getElementById('videoCharacterEditorMount')
      if (videoCharacterEditor) {
        videoCharacterEditorRoot = createRoot(videoCharacterEditor)
        videoCharacterEditorRoot.render(<Suspense fallback={<LoadingState message="Loading character editor…" />}><VideoCharacterEditor mount={videoCharacterEditor} /></Suspense>)
      }
      workspaceDocument.querySelectorAll<HTMLElement>('[data-react-studio-heading="true"]').forEach((mount) => {
        const root = createRoot(mount)
        studioLibraryHeadingRoots.set(mount, root)
        root.render(<VideoStudioSectionHeading mount={mount} />)
      })
      workspaceDocument.querySelectorAll<HTMLElement>('[data-react-settings-heading="true"]').forEach((mount) => {
        const root = createRoot(mount)
        settingsSectionHeadingRoots.set(mount, root)
        root.render(<SettingsSectionHeading mount={mount} />)
      })
      const enrollmentPrompt = workspaceDocument.getElementById('enrollmentPrompt')
      if (enrollmentPrompt) {
        speakerEnrollmentPromptRoot?.unmount()
        speakerEnrollmentPromptRoot = createRoot(enrollmentPrompt)
        speakerEnrollmentPromptRoot.render(<SpeakerEnrollmentPrompt mount={enrollmentPrompt} />)
      }
      const enrollmentHint = workspaceDocument.getElementById('enrollHint')
      if (enrollmentHint) {
        speakerEnrollmentHintRoot?.unmount()
        speakerEnrollmentHintRoot = createRoot(enrollmentHint)
        speakerEnrollmentHintRoot.render(<SpeakerEnrollmentHint mount={enrollmentHint} />)
      }
      const profileAdminActions = workspaceDocument.getElementById('profileAdminActionsMount')
      if (profileAdminActions) {
        profileAdminActionsRoot?.unmount()
        profileAdminActionsRoot = createRoot(profileAdminActions)
        profileAdminActionsRoot.render(<ProfileAdminActions mount={profileAdminActions} />)
      }
      const enrollmentToggle = workspaceDocument.getElementById('startEnrollmentMount')
      if (enrollmentToggle) {
        const flow = workspaceDocument.getElementById('enrollmentFlow')
        speakerEnrollmentToggleRoot?.unmount()
        speakerEnrollmentToggleRoot = createRoot(enrollmentToggle)
        if (flow) speakerEnrollmentToggleRoot.render(<SpeakerEnrollmentToggle mount={enrollmentToggle} flow={flow} />)
      }
      const enrollmentSelectors = workspaceDocument.getElementById('enrollmentSelectorsMount')
      if (enrollmentSelectors) {
        speakerEnrollmentSelectorsRoot?.unmount()
        let initialState: EnrollmentSelectorState = { profiles:[], languages:[], profileId:'', language:'en', profileDisabled:false, languageDisabled:false }
        try {
          const parsed = JSON.parse(enrollmentSelectors.dataset.state || '{}')
          if (Array.isArray(parsed.profiles) && Array.isArray(parsed.languages)) initialState = parsed
        } catch { /* controller will publish selector state */ }
        speakerEnrollmentSelectorsRoot = createRoot(enrollmentSelectors)
        speakerEnrollmentSelectorsRoot.render(<SpeakerEnrollmentSelectors mount={enrollmentSelectors} initialState={initialState} />)
      }
      const profileNameAfterMount = workspaceDocument.getElementById('profileNameAfterMount')
      if (profileNameAfterMount) {
        const panel = workspaceDocument.getElementById('profileNameAfter')
        profileNameAfterRoot?.unmount()
        let initialState: ProfileNameAfterState = { label:'Save profile', showProfileName:true, showInitialAdmin:false, showAdminPassword:false, explanation:'All three samples are recorded. Save the voice profile and its admin authorization together.' }
        try {
          const parsed = JSON.parse(profileNameAfterMount.dataset.state || '{}')
          if (typeof parsed.label === 'string') initialState = parsed
        } catch { /* use the initial save form state */ }
        profileNameAfterRoot = createRoot(profileNameAfterMount)
        if (panel) profileNameAfterRoot.render(<ProfileNameAfter mount={profileNameAfterMount} panel={panel} initialState={initialState} />)
      }
      const speakerRecordingLabel = workspaceDocument.getElementById('startRecordingButtonLabelMount')
      if (speakerRecordingLabel) {
        speakerRecordingLabelRoot?.unmount()
        speakerRecordingLabelRoot = createRoot(speakerRecordingLabel)
        speakerRecordingLabelRoot.render(<SpeakerRecordingLabel mount={speakerRecordingLabel} />)
      }

      const voiceInputMode = workspaceDocument.getElementById('voiceInputModeControl')
      const voiceInputModeSelect = workspaceDocument.getElementById('voiceInputModeSelect')
      const voiceInputModeHint = workspaceDocument.getElementById('voiceInputModeHint')
      if (voiceInputMode && voiceInputModeSelect instanceof workspaceDocument.defaultView!.HTMLSelectElement && voiceInputModeHint) {
        voiceInputMode.dataset.reactVoiceInputMode = 'true'
        voiceInputModeRoot?.unmount()
        voiceInputModeRoot = createRoot(voiceInputMode)
        voiceInputModeRoot.render(<VoiceInputMode
          mount={voiceInputMode}
          initialState={{
            mode: voiceInputModeSelect.value === 'open' ? 'open' : 'profiles',
            disabled: voiceInputModeSelect.disabled,
            hint: voiceInputModeHint.textContent || '',
          }}
        />)
      }

      const speechOutputMode = workspaceDocument.getElementById('speechOutputSettings')
      const speechOutputModeSelect = workspaceDocument.getElementById('speechOutputModeSelect')
      if (speechOutputMode && speechOutputModeSelect instanceof workspaceDocument.defaultView!.HTMLSelectElement) {
        speechOutputMode.dataset.reactSpeechOutputMode = 'true'
        speechOutputModeRoot?.unmount()
        speechOutputModeRoot = createRoot(speechOutputMode)
        speechOutputModeRoot.render(<SpeechOutputMode
          mount={speechOutputMode}
          initialMode={speechOutputModeSelect.value === 'voice_only' ? 'voice_only' : 'always'}
        />)
      }

      const chatContextSettings = workspaceDocument.getElementById('chatContextSettings')
      const contextWindowSelect = workspaceDocument.getElementById('contextWindowSelect')
      const conversationHistorySelect = workspaceDocument.getElementById('conversationHistorySelect')
      const contextWindowModelSupport = workspaceDocument.getElementById('contextWindowModelSupport')
      if (chatContextSettings
        && contextWindowSelect instanceof workspaceDocument.defaultView!.HTMLSelectElement
        && conversationHistorySelect instanceof workspaceDocument.defaultView!.HTMLSelectElement
        && contextWindowModelSupport) {
        chatContextSettings.dataset.reactChatContext = 'true'
        chatContextSettingsRoot?.unmount()
        chatContextSettingsRoot = createRoot(chatContextSettings)
        chatContextSettingsRoot.render(<ChatContextSettings
          mount={chatContextSettings}
          initialState={{
            options: Array.from(contextWindowSelect.options).map((option) => ({ value: option.value, label: option.textContent || option.value })),
            contextWindow: contextWindowSelect.value,
            historyLimit: conversationHistorySelect.value,
            modelSupport: contextWindowModelSupport.textContent || '',
          }}
        />)
      }

      const approvalList = workspaceDocument.getElementById('approvalList')
      if (approvalList) {
        approvalList.dataset.reactApprovals = 'true'
        approvalSettingsRoot?.unmount()
        approvalSettingsRoot = createRoot(approvalList)
        approvalSettingsRoot.render(<ApprovalSettings mount={approvalList} initialApprovals={[]} />)
      }

      const voiceReadiness = workspaceDocument.getElementById('voiceReadinessSettings')
      if (voiceReadiness) {
        voiceReadiness.dataset.reactVoiceReadiness = 'true'
        voiceReadinessSettingsRoot?.unmount()
        voiceReadinessSettingsRoot = createRoot(voiceReadiness)
        voiceReadinessSettingsRoot.render(<VoiceReadinessSettings
          mount={voiceReadiness}
          initialState={{requirements:[],summary:'Checking local components…',installationNote:'Finding Tara’s installation location…'}}
        />)
      }

      const modelReviewThreshold = workspaceDocument.getElementById('modelReviewThreshold')
      const reviewApprovalInput = workspaceDocument.getElementById('videoReviewApprovalPercent')
      const reviewIterationsInput = workspaceDocument.getElementById('videoReviewMaxIterations')
      if (modelReviewThreshold
        && reviewApprovalInput instanceof workspaceDocument.defaultView!.HTMLInputElement
        && reviewIterationsInput instanceof workspaceDocument.defaultView!.HTMLInputElement) {
        modelReviewThreshold.dataset.reactReviewThreshold = 'true'
        reviewThresholdSettingsRoot?.unmount()
        reviewThresholdSettingsRoot = createRoot(modelReviewThreshold)
        reviewThresholdSettingsRoot.render(<ReviewThresholdSettings
          mount={modelReviewThreshold}
          initialState={{approvalPercent:reviewApprovalInput.value, maxIterations:reviewIterationsInput.value}}
        />)
      }

      const modelCapabilityActions = workspaceDocument.getElementById('modelCapabilityActions')
      if (modelCapabilityActions) {
        modelCapabilityActionsRoot?.unmount()
        modelCapabilityActionsRoot = createRoot(modelCapabilityActions)
        modelCapabilityActionsRoot.render(<ModelCapabilityActions mount={modelCapabilityActions} />)
      }

      const voiceLibrary = workspaceDocument.getElementById('voiceLibrarySettings')
      if (voiceLibrary) {
        voiceLibraryRoot?.unmount()
        voiceLibraryRoot = createRoot(voiceLibrary)
        voiceLibraryRoot.render(<VoiceLibrary mount={voiceLibrary} initialState={{voices:[],selectedVoice:''}} />)
      }

      const videoLanguages = workspaceDocument.getElementById('videoLanguagesSettings')
      if (videoLanguages) {
        videoLanguagesRoot?.unmount()
        videoLanguagesRoot = createRoot(videoLanguages)
        videoLanguagesRoot.render(<VideoLanguages mount={videoLanguages} />)
      }

      const speakerModelForm = workspaceDocument.getElementById('speakerModelForm')
      if (speakerModelForm instanceof workspaceDocument.defaultView!.HTMLFormElement) {
        speakerModelSettingsRoot?.unmount()
        speakerModelSettingsRoot = createRoot(speakerModelForm)
        speakerModelSettingsRoot.render(<SpeakerModelSettings
          mount={speakerModelForm}
          initialPath={speakerModelForm.dataset.modelPath || ''}
        />)
      }

      const speakerProfilesList = workspaceDocument.getElementById('speakerProfilesList')
      if (speakerProfilesList instanceof workspaceDocument.defaultView!.HTMLUListElement) {
        speakerProfilesList.dataset.reactProfiles = 'true'
        speakerProfileListRoot?.unmount()
        speakerProfileListRoot = createRoot(speakerProfilesList)
        speakerProfileListRoot.render(<SpeakerProfileList
          mount={speakerProfilesList}
          initialState={{profiles:[],adminConfigured:false,languageNames:{}}}
        />)
      }

      const adminProfileTarget = workspaceDocument.getElementById('adminTargetProfileMount')
      if (adminProfileTarget) {
        adminProfileTarget.dataset.reactAdminTarget = 'true'
        adminProfileTargetRoot?.unmount()
        let initialState: {options:Array<{id:string;label:string}>;selected:string} = {options:[], selected:''}
        try {
          const parsed = JSON.parse(adminProfileTarget.dataset.profileState || '{}')
          if (Array.isArray(parsed.options)) initialState = parsed
        } catch { /* use empty options until the settings API supplies them */ }
        adminProfileTargetRoot = createRoot(adminProfileTarget)
        adminProfileTargetRoot.render(<AdminProfileTarget mount={adminProfileTarget} initialState={initialState} />)
      }
      const adminPasswordForm = workspaceDocument.getElementById('changeAdminPasswordForm')
      if (adminPasswordForm instanceof workspaceDocument.defaultView!.HTMLFormElement) {
        adminPasswordChangeRoot?.unmount()
        adminPasswordChangeRoot = createRoot(adminPasswordForm)
        adminPasswordChangeRoot.render(<AdminPasswordChange mount={adminPasswordForm} />)
      }

      const skillsList = workspaceDocument.getElementById('skillsList')
      if (skillsList instanceof workspaceDocument.defaultView!.HTMLUListElement) {
        skillsList.dataset.reactSkills = 'true'
        skillListRoot?.unmount()
        let initialState: {skills:Array<{id:string;name:string;description:string;source?:string;enabled:boolean}>} = {skills:[]}
        try {
          const parsed = JSON.parse(skillsList.dataset.skillsState || '{}')
          if (Array.isArray(parsed.skills)) initialState = parsed
        } catch { /* use empty skills until the settings API supplies them */ }
        skillListRoot = createRoot(skillsList)
        skillListRoot.render(<SkillList mount={skillsList} initialState={initialState} />)
      }

      const skillDownloadForm = workspaceDocument.getElementById('downloadSkillForm')
      if (skillDownloadForm instanceof workspaceDocument.defaultView!.HTMLFormElement) {
        skillDownloadFormRoot?.unmount()
        skillDownloadFormRoot = createRoot(skillDownloadForm)
        skillDownloadFormRoot.render(<SkillDownloadForm mount={skillDownloadForm} />)
      }

      const outputDirectoriesForm = workspaceDocument.getElementById('outputDirectoriesForm')
      if (outputDirectoriesForm instanceof workspaceDocument.defaultView!.HTMLFormElement) {
        outputDirectoriesForm.dataset.reactOutputDirectories = 'true'
        outputDirectoriesFormRoot?.unmount()
        outputDirectoriesFormRoot = createRoot(outputDirectoriesForm)
        outputDirectoriesFormRoot.render(<OutputDirectoriesForm mount={outputDirectoriesForm} />)
      }

      const mcpServerForm = workspaceDocument.getElementById('mcpServerForm')
      if (mcpServerForm instanceof workspaceDocument.defaultView!.HTMLFormElement) {
        mcpServerFormRoot?.unmount()
        mcpServerFormRoot = createRoot(mcpServerForm)
        mcpServerFormRoot.render(<McpServerForm mount={mcpServerForm} />)
      }

      const mcpServersList = workspaceDocument.getElementById('mcpServersList')
      if (mcpServersList instanceof workspaceDocument.defaultView!.HTMLUListElement) {
        mcpServersList.dataset.reactMcpServers = 'true'
        mcpServerListRoot?.unmount()
        let initialState: {servers:Array<{id:string;name:string;status:string;tool_count?:number;error?:string;tools?:string[]}>} = {servers:[]}
        try {
          const parsed = JSON.parse(mcpServersList.dataset.mcpServersState || '{}')
          if (Array.isArray(parsed.servers)) initialState = parsed
        } catch { /* use empty list until settings load */ }
        mcpServerListRoot = createRoot(mcpServersList)
        mcpServerListRoot.render(<McpServerList mount={mcpServersList} initialState={initialState} />)
      }

      const modelCatalogFilters = workspaceDocument.getElementById('modelCatalogFilters')
      if (modelCatalogFilters) {
        modelCatalogFiltersRoot?.unmount()
        modelCatalogFiltersRoot = createRoot(modelCatalogFilters)
        modelCatalogFiltersRoot.render(<ModelCatalogFilters mount={modelCatalogFilters} />)
      }

      const modelDiscoveryControls = workspaceDocument.getElementById('modelDiscoveryControls')
      if (modelDiscoveryControls) {
        modelDiscoveryControls.dataset.reactModelDiscovery = 'true'
        modelDiscoveryControlsRoot?.unmount()
        let initialState:{interval:number;status:string;enabled:boolean} = {interval:30,status:'Loading discovery status…',enabled:true}
        try {
          const parsed=JSON.parse(modelDiscoveryControls.dataset.discoveryState||'{}')
          if(typeof parsed.interval==='number'&&typeof parsed.status==='string'&&typeof parsed.enabled==='boolean') initialState=parsed
        } catch { /* use loading state until discovery responds */ }
        modelDiscoveryControlsRoot=createRoot(modelDiscoveryControls)
        modelDiscoveryControlsRoot.render(<ModelDiscoveryControls mount={modelDiscoveryControls} initialState={initialState} />)
      }

      const modelActivity = workspaceDocument.getElementById('modelActivity')
      const modelPanel = workspaceDocument.getElementById('tab-models')
      if (modelActivity && modelPanel) {
        modelActivityRoot?.unmount()
        modelActivityRoot = createRoot(modelActivity)
        modelActivityRoot.render(<ModelActivity panel={modelPanel} />)
      }

      const modelInventory = workspaceDocument.getElementById('aiModelInventory')
      if (modelInventory instanceof workspaceDocument.defaultView!.HTMLUListElement) {
        modelInventory.dataset.reactModelInventory = 'true'
        modelInventoryRoot?.unmount()
        let initialModels:Array<{name:string;provider:string;installed:boolean;hint?:string}> = []
        try {
          const parsed=JSON.parse(modelInventory.dataset.modelInventoryState||'{}')
          if(Array.isArray(parsed.models))initialModels=parsed.models
        } catch { /* wait for the model capability API */ }
        modelInventoryRoot=createRoot(modelInventory)
        modelInventoryRoot.render(<ModelInventory mount={modelInventory} initialModels={initialModels} />)
      }

      const modelCapabilityList = workspaceDocument.getElementById('modelCapabilityList')
      if (modelCapabilityList) {
        modelCapabilityList.dataset.reactModelCapabilities = 'true'
        modelCapabilityRoot?.unmount()
      modelCapabilityActionsRoot?.unmount()
        let initialCapabilities: Array<{id:string;name:string;description:string;selected:string;compatible_models:Array<{id:string;name:string;provider:string}>;status:string;hint:string;installed_model:string}> = []
        try {
          const parsed = JSON.parse(modelCapabilityList.dataset.modelCapabilityState || '{}')
          if (Array.isArray(parsed.capabilities)) initialCapabilities = parsed.capabilities
        } catch { /* wait for the model capability API */ }
        modelCapabilityRoot = createRoot(modelCapabilityList)
        modelCapabilityRoot.render(<ModelCapabilitySettings mount={modelCapabilityList} initialCapabilities={initialCapabilities} />)
      }

      const installedChatModels = workspaceDocument.getElementById('installedChatModels')
      if (installedChatModels) {
        installedChatModels.dataset.reactInstalledModels = 'true'
        installedModelListRoot?.unmount()
        let initialModels: Array<{name:string;status:string;disabled:boolean;title:string}> = []
        try {
          const parsed = JSON.parse(installedChatModels.dataset.installedModelState || '{}')
          if (Array.isArray(parsed.models)) initialModels = parsed.models
        } catch { /* wait for the installed model list */ }
        installedModelListRoot = createRoot(installedChatModels)
        installedModelListRoot.render(<InstalledModelList mount={installedChatModels} initialModels={initialModels} />)
      }

      const modelSetupProgress = workspaceDocument.getElementById('modelSetupProgress')
      if (modelSetupProgress) {
        modelSetupProgress.dataset.reactModelSetupProgress = 'true'
        modelSetupProgressRoot?.unmount()
        let initialState: {job_id:string;model_name:string;kind:string;status:string;phase:string;progress:string;progress_percent:number;resumable:boolean} | null = null
        try {
          const parsed = JSON.parse(modelSetupProgress.dataset.setupProgressState || '{}')
          if (parsed.active) initialState = parsed.active
        } catch { /* wait for the setup status API */ }
        modelSetupProgressRoot = createRoot(modelSetupProgress)
        modelSetupProgressRoot.render(<ModelSetupProgress mount={modelSetupProgress} initialState={initialState} />)
      }

      const recommendedChatModels = workspaceDocument.getElementById('modelSetupGrid')
      if (recommendedChatModels) {
        recommendedChatModels.dataset.reactRecommendedModels = 'true'
        recommendedChatModelsRoot?.unmount()
        let initialState: {loaded?:boolean;specifications:{memory_gb?:number;free_disk_gb?:number};text_model:{runner_installed:boolean;installed_models:string[];selected:string;suggested:Array<{id:string;name:string;memory_gb:number;size_gb:number}>};operation_active:boolean} = {loaded:false,specifications:{},text_model:{runner_installed:false,installed_models:[],selected:'',suggested:[]},operation_active:false}
        try {
          const parsed = JSON.parse(recommendedChatModels.dataset.recommendedModelState || '{}')
          if (parsed.text_model && Array.isArray(parsed.text_model.suggested)) initialState = { ...parsed, loaded:true }
        } catch { /* wait for local model setup data */ }
        recommendedChatModelsRoot = createRoot(recommendedChatModels)
        recommendedChatModelsRoot.render(<RecommendedChatModels mount={recommendedChatModels} initialState={initialState} />)
      }

      const modelDiscoveryCandidates = workspaceDocument.getElementById('modelDiscoveryCandidates')
      if (modelDiscoveryCandidates) {
        modelDiscoveryCandidates.dataset.reactModelDiscoveryCandidates = 'true'
        modelDiscoveryCandidatesRoot?.unmount()
        const initialState = { candidates:[], installed_models:[], specifications:{}, ollama_installed:false, running:false, operation_active:false, empty_message:'No catalog results yet. Refresh to discover open models.', errors_message:'', notice:'' }
        modelDiscoveryCandidatesRoot = createRoot(modelDiscoveryCandidates)
        modelDiscoveryCandidatesRoot.render(<ModelDiscoveryCandidates mount={modelDiscoveryCandidates} initialState={initialState} />)
      }

      const appearanceSettings = workspaceDocument.getElementById('appearanceSettingsMount')
      if (appearanceSettings) {
        appearanceSettingsRoot?.unmount()
        appearanceSettingsRoot = createRoot(appearanceSettings)
        appearanceSettingsRoot.render(<AppearanceSettings mount={appearanceSettings} />)
      }

      const legacySelect = workspaceDocument.getElementById('responseMode')
      const topbar = workspaceDocument.querySelector<HTMLElement>('.topbar')
      const workspaceTitle = workspaceDocument.getElementById('workspaceTitle')
      const workspaceSubtitle = workspaceDocument.getElementById('workspaceSubtitle')
      if (topbar && workspaceTitle && workspaceSubtitle && legacySelect instanceof workspaceDocument.defaultView!.HTMLSelectElement) {
        const shell = workspaceDocument.getElementById('appShell')
        const videoDialog = workspaceDocument.getElementById('videoDialog')
        const settingsDialog = workspaceDocument.getElementById('settingsDialog')
        workspaceTopbarRoot?.unmount()
        workspaceTopbarRoot = createRoot(topbar)
        if (shell && videoDialog && settingsDialog) workspaceTopbarRoot.render(<WorkspaceTopbar
          legacySelect={legacySelect}
          title={workspaceTitle.textContent || ''}
          subtitle={workspaceSubtitle.textContent || ''}
          shell={shell}
          videoDialog={videoDialog}
          settingsDialog={settingsDialog}
          body={workspaceDocument.body}
        />)
      }

      const chatModelSelect = workspaceDocument.getElementById('chatModelSelect')
      if (chatModelSelect instanceof workspaceDocument.defaultView!.HTMLSelectElement) {
        chatModelPickerRoot?.unmount()
        const initialModels = Array.from(chatModelSelect.options)
          .filter((option) => option.value)
          .map((option) => ({ id: option.value, label: option.textContent || option.value }))
        chatModelPickerRoot = createRoot(chatModelSelect)
        chatModelPickerRoot.render(
          <ChatModelPicker
            select={chatModelSelect}
            initialModels={initialModels}
            initialSelected={chatModelSelect.value}
          />,
        )
      }

      const attachmentWrap = workspaceDocument.querySelector('.attachment-menu-wrap')
      const attachmentInput = workspaceDocument.getElementById('attachmentInput')
      if (attachmentWrap && attachmentInput instanceof workspaceDocument.defaultView!.HTMLInputElement) {
        attachmentMenuRoot?.unmount()
        attachmentMenuRoot = createRoot(attachmentWrap)
        attachmentMenuRoot.render(<AttachmentMenu fileInput={attachmentInput} />)
      }

      const attachmentTray = workspaceDocument.getElementById('attachmentTray')
      if (attachmentTray) {
        let initialFiles:Array<{name:string;size:number}> = []
        try {
          const parsed=JSON.parse(attachmentTray.dataset.attachmentState||'{}')
          if(Array.isArray(parsed.files))initialFiles=parsed.files
        } catch { /* no files selected yet */ }
        attachmentTrayRoot?.unmount()
        attachmentTrayRoot=createRoot(attachmentTray)
        attachmentTrayRoot.render(<AttachmentTray mount={attachmentTray} initialFiles={initialFiles} />)
      }

      const voiceHint = workspaceDocument.getElementById('composerHint')
      if (voiceHint) {
        voiceHintRoot?.unmount()
        voiceHint.dataset.reactVoiceHint = 'true'
        voiceHintRoot = createRoot(voiceHint)
        voiceHintRoot.render(<VoiceHint element={voiceHint} initialText={voiceHint.textContent || ''} />)
      }

      const chatSidebarContent = workspaceDocument.getElementById('chatSidebarContent')
      if (chatSidebarContent && chatSidebarContent !== mountedChatSidebarContent) {
        let initialConversationState = { conversations: [] as Array<{ id: string; title?: string; kind?: string; message_count?: number }>, activeId: '', workingIds: [] as string[] }
        try {
          const existingList = workspaceDocument.getElementById('conversationList')
          const parsed = JSON.parse(existingList?.dataset.conversationState || '{}')
          if (Array.isArray(parsed.conversations) && Array.isArray(parsed.workingIds)) initialConversationState = parsed
        } catch { /* the legacy loader may not have populated the list yet */ }
        conversationListRoot?.unmount()
        conversationListRoot = createRoot(chatSidebarContent)
        mountedChatSidebarContent = chatSidebarContent
        conversationListRoot.render(<ConversationListErrorBoundary><ChatSidebarContent initialState={initialConversationState} /></ConversationListErrorBoundary>)
      }

      const welcome = workspaceDocument.getElementById('welcome')
      if (welcome) {
        welcomeRoot?.unmount()
        welcomeRoot = createRoot(welcome)
        welcomeRoot.render(<WelcomeScreen mount={welcome} />)
      }

      const brandHeading = workspaceDocument.getElementById('brandHeadingMount')
      if (brandHeading) {
        brandHeadingRoot?.unmount()
        brandHeadingRoot = createRoot(brandHeading)
        brandHeadingRoot.render(<BrandHeading />)
      }
      const videoSidebarContent = workspaceDocument.getElementById('videoSidebarContent')
      if (videoSidebarContent) {
        videoSidebarContent.dataset.reactSidebar = 'true'
        videoSidebarContentRoot?.unmount()
        videoSidebarContentRoot = createRoot(videoSidebarContent)
        videoSidebarContentRoot.render(<VideoSidebarContent mount={videoSidebarContent} />)
      }
      const imageStudioMount = workspaceDocument.getElementById('imageStudioPageMount')
      const imageSidebarMount = workspaceDocument.getElementById('imageSidebarContent')
      if (imageStudioMount && imageSidebarMount) {
        imageStudioRoot?.unmount()
        imageStudioRoot = createRoot(imageStudioMount)
        imageStudioRoot.render(<Suspense fallback={<LoadingState message="Loading Image Studio…" />}><ImageStudio mount={imageStudioMount} sidebar={imageSidebarMount} /></Suspense>)
      }
      for (const id of ['navHome', 'navImage', 'navVideo', 'settingsRailButton', 'studioSidebarBin', 'memoryButton']) {
        const mount = workspaceDocument.getElementById(id)
        if (!mount) continue
        const root = createRoot(mount)
        utilityNavigationIconRoots.set(mount, root)
        if (id === 'settingsRailButton') {
          const svg = mount.querySelector<SVGSVGElement>('svg')
          const parent = svg?.parentElement
          if (svg && parent) root.render(<SettingsRailIcon svg={svg} parent={parent} mount={mount} />)
        } else root.render(<UtilityNavigationIcon mount={mount} />)
      }

      const micButton = workspaceDocument.getElementById('micButton')
      const micButtonElement = micButton instanceof workspaceDocument.defaultView!.HTMLButtonElement ? micButton : null
      if (micButtonElement) {
        micButtonRoot?.unmount()
        micButtonRoot = createRoot(micButtonElement)
        micButtonRoot.render(<MicButtonContent button={micButtonElement} />)
      }

      const handsFreeButton = workspaceDocument.getElementById('handsFreeButton')
      const handsFreeButtonElement = handsFreeButton instanceof workspaceDocument.defaultView!.HTMLButtonElement ? handsFreeButton : null
      if (handsFreeButtonElement) {
        handsFreeButtonRoot?.unmount()
        handsFreeButtonRoot = createRoot(handsFreeButtonElement)
        handsFreeButtonRoot.render(<HandsFreeButtonContent button={handsFreeButtonElement} />)
      }

      const sendButton = workspaceDocument.getElementById('sendButton')
      const sendButtonElement = sendButton instanceof workspaceDocument.defaultView!.HTMLButtonElement ? sendButton : null
      if (sendButtonElement) {
        sendButtonRoot?.unmount()
        sendButtonElement.dataset.reactSendIcon = 'true'
        sendButtonRoot = createRoot(sendButtonElement)
        sendButtonRoot.render(
          <SendButtonContent
            button={sendButtonElement}
            initialWorking={sendButtonElement.classList.contains('is-stop')}
          />,
        )
      }

      const jumpLatestButton = workspaceDocument.getElementById('jumpLatestButton')
      if (jumpLatestButton) {
        jumpLatestButtonRoot?.unmount()
        jumpLatestButtonRoot = createRoot(jumpLatestButton)
        jumpLatestButtonRoot.render(<JumpLatestIcon button={jumpLatestButton} />)
      }

      const MutationObserverInFrame = workspaceDocument.defaultView?.MutationObserver
      const messages = workspaceDocument.getElementById('messages')
      const conversationHistory = workspaceDocument.getElementById('conversationHistoryMount')
      if (conversationHistory) {
        conversationHistoryRoot?.unmount()
        conversationHistory.dataset.reactConversationHistory = 'true'
        conversationHistoryRoot = createRoot(conversationHistory)
        conversationHistoryRoot.render(<ConversationHistory mount={conversationHistory} />)
      }
      if (messages && MutationObserverInFrame) {
        const syncMessageToolbars = () => {
          const isHistoryOwned = (mount: Element) => Boolean(mount.closest('#conversationHistoryMount') && !mount.closest('[data-legacy-live-message="true"]'))
          for (const [mount, root] of assistantAvatarRoots) {
            if (!messages.contains(mount)) { root.unmount(); assistantAvatarRoots.delete(mount) }
          }
          messages.querySelectorAll<HTMLElement>('.avatar[data-react-assistant-avatar="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (assistantAvatarRoots.has(mount)) return
            const root = createRoot(mount)
            assistantAvatarRoots.set(mount, root)
            root.render(<AssistantAvatar />)
          })
          for (const [mount, root] of messageSpeakerRoots) {
            if (!messages.contains(mount)) { root.unmount(); messageSpeakerRoots.delete(mount) }
          }
          messages.querySelectorAll<HTMLElement>('.speaker[data-react-message-speaker="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (messageSpeakerRoots.has(mount)) return
            const root = createRoot(mount)
            messageSpeakerRoots.set(mount, root)
            root.render(<MessageSpeaker label={mount.dataset.messageLabel || ''} />)
          })
          for (const [mount, root] of messageTimestampRoots) {
            if (!messages.contains(mount)) { root.unmount(); messageTimestampRoots.delete(mount) }
          }
          messages.querySelectorAll<HTMLTimeElement>('.message-meta time[data-react-message-time="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (messageTimestampRoots.has(mount)) return
            const root = createRoot(mount)
            messageTimestampRoots.set(mount, root)
            root.render(<MessageTimestamp mount={mount} />)
          })
          for (const [mount, root] of messageToolbarRoots) {
            if (!messages.contains(mount)) {
              root.unmount()
              messageToolbarRoots.delete(mount)
            }
          }
          messages.querySelectorAll<HTMLElement>('.message-tools[data-react-message-toolbar="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (messageToolbarRoots.has(mount)) return
            const role = mount.dataset.messageRole === 'user' ? 'user' : 'assistant'
            const root = createRoot(mount)
            messageToolbarRoots.set(mount, root)
            root.render(<MessageToolbar
              mount={mount}
              role={role}
              editDisabled={mount.dataset.editDisabled === 'true'}
              deleteDisabled={mount.dataset.deleteDisabled === 'true'}
            />)
          })
          for (const [mount, root] of messageWorkRoots) {
            if (!messages.contains(mount)) {
              root.unmount()
              messageWorkRoots.delete(mount)
            }
          }
          messages.querySelectorAll<HTMLElement>('.message-work-react[data-react-message-work="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (messageWorkRoots.has(mount)) return
            let initialState = {items:[] as string[],status:'Tara is getting started…'}
            try {
              const parsed = JSON.parse(mount.dataset.workState || '{}')
              if (Array.isArray(parsed.items) && typeof parsed.status === 'string') initialState = parsed
            } catch { /* use the initial progress message */ }
            const root = createRoot(mount)
            messageWorkRoots.set(mount, root)
            root.render(<MessageWorkProgress mount={mount} initialState={initialState} />)
          })
          for (const [mount, root] of userMessageRoots) {
            if (!messages.contains(mount)) {
              root.unmount()
              userMessageRoots.delete(mount)
            }
          }
          for (const [mount, root] of messageAttachmentRoots) {
            if (!messages.contains(mount)) { root.unmount(); messageAttachmentRoots.delete(mount) }
          }
          for (const [mount, root] of assistantReplyRoots) {
            if (!messages.contains(mount)) { root.unmount(); assistantReplyRoots.delete(mount) }
          }
          messages.querySelectorAll<HTMLElement>('.assistant-reply[data-react-assistant-reply="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (assistantReplyRoots.has(mount)) return
            const root = createRoot(mount)
            assistantReplyRoots.set(mount, root)
            root.render(<AssistantReply mount={mount} />)
          })
          messages.querySelectorAll<HTMLElement>('.message-attachments[data-react-message-attachments="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (messageAttachmentRoots.has(mount)) return
            const root = createRoot(mount)
            messageAttachmentRoots.set(mount, root)
            root.render(<MessageAttachments mount={mount} />)
          })
          messages.querySelectorAll<HTMLElement>('.message.user .bubble[data-react-user-message="true"]').forEach((mount) => {
            if (isHistoryOwned(mount)) return
            if (userMessageRoots.has(mount)) return
            const root = createRoot(mount)
            userMessageRoots.set(mount, root)
            root.render(<UserMessageBubble mount={mount} initialText={mount.dataset.messageText || mount.textContent || ''} />)
          })
        }
        syncMessageToolbars()
        const messagesObserver = new MutationObserverInFrame(syncMessageToolbars)
        messagesObserver.observe(messages, { childList: true, subtree: true })
        messageToolbarObserver = messagesObserver
      }

      const videoProjects = workspaceDocument.getElementById('videoProjects')
      if (videoProjects && MutationObserverInFrame) {
        videoProjects.dataset.reactVideoProjectsList = 'true'
        videoProjectsListRoot?.unmount()
        videoProjectsListRoot = createRoot(videoProjects)
        videoProjectsListRoot.render(<VideoProjectsList mount={videoProjects} />)
        const syncVideoProjectLabels = () => {
          for (const [mount, root] of videoProjectLabelRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectLabelRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectStatusRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectStatusRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectSubtitleRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectSubtitleRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectSectionUpdateRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectSectionUpdateRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectHistoryRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectHistoryRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectDeleteConfirmRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectDeleteConfirmRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectCancelRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectCancelRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectGenerateRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectGenerateRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectSelectRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectSelectRoots.delete(mount) }
          }
          for (const [mount, root] of videoProjectDeleteButtonRoots) {
            if (!videoProjects.contains(mount)) { root.unmount(); videoProjectDeleteButtonRoots.delete(mount) }
          }
          videoProjects.querySelectorAll<HTMLButtonElement>('[data-react-video-project-select="true"]').forEach((mount) => {
            if (videoProjectSelectRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectSelectRoots.set(mount, root)
            root.render(<VideoProjectSelect mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLButtonElement>('[data-react-video-project-delete-button="true"]').forEach((mount) => {
            if (videoProjectDeleteButtonRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectDeleteButtonRoots.set(mount, root)
            root.render(<VideoProjectDeleteButton mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLElement>('[data-react-video-project-status="true"]').forEach((mount) => {
            if (videoProjectStatusRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectStatusRoots.set(mount, root)
            root.render(<VideoProjectLiveStatus mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLElement>('[data-react-video-project-subtitle="true"]').forEach((mount) => {
            if (videoProjectSubtitleRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectSubtitleRoots.set(mount, root)
            root.render(<VideoProjectSubtitleEditor mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLElement>('[data-react-video-project-section-update="true"]').forEach((mount) => {
            if (videoProjectSectionUpdateRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectSectionUpdateRoots.set(mount, root)
            root.render(<VideoProjectSectionUpdate mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLElement>('[data-react-video-project-history="true"]').forEach((mount) => {
            if (videoProjectHistoryRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectHistoryRoots.set(mount, root)
            root.render(<VideoProjectText mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLElement>('[data-react-video-project-delete-confirm="true"]').forEach((mount) => {
            if (videoProjectDeleteConfirmRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectDeleteConfirmRoots.set(mount, root)
            root.render(<VideoProjectDeleteConfirmation
              mount={mount}
              title={mount.dataset.projectTitle || ''}
              generated={mount.dataset.generated === 'true'}
              projectId={mount.dataset.projectId || ''}
            />)
          })
          videoProjects.querySelectorAll<HTMLButtonElement>('[data-react-video-project-cancel="true"]').forEach((mount) => {
            if (videoProjectCancelRoots.has(mount)) return
            const root = createRoot(mount)
            videoProjectCancelRoots.set(mount, root)
            root.render(<VideoProjectCancel mount={mount} />)
          })
          videoProjects.querySelectorAll<HTMLButtonElement>('[data-react-video-project-generate="true"]').forEach((mount) => {
            if (videoProjectGenerateRoots.has(mount)) return
            const root = createRoot(mount)
            root.render(<VideoProjectGenerate mount={mount} />)
            videoProjectGenerateRoots.set(mount, root)
          })
        }
        syncVideoProjectLabels()
        videoProjectLabelsObserver = new MutationObserverInFrame(syncVideoProjectLabels)
        videoProjectLabelsObserver.observe(videoProjects, { childList: true, subtree: true })
      }
    }

    mountStatus()
    stopController = startWorkspaceController()

    return () => {
      stopController()
      workspaceTopbarRoot?.unmount()
      chatModelPickerRoot?.unmount()
      attachmentMenuRoot?.unmount()
      attachmentTrayRoot?.unmount()
      voiceHintRoot?.unmount()
      globalToastRoot?.unmount()
      confirmDialogRoot?.unmount()
      adminPasswordDialogRoot?.unmount()
      textPromptDialogRoot?.unmount()
      mediaLightboxRoot?.unmount()
      videoFeedbackRoot?.unmount()
      pipelineQueueRoot?.unmount()
      pipelineQueueElement?.remove()
      modelSetupMachineStatusRoot?.unmount()
      modelCapabilityFeedbackRoot?.unmount()
      conversationListRoot?.unmount()
      mountedChatSidebarContent = null
      welcomeRoot?.unmount()
      brandHeadingRoot?.unmount()
      videoSidebarContentRoot?.unmount()
      imageStudioRoot?.unmount()
      utilityNavigationIconRoots.forEach((root) => root.unmount())
      utilityNavigationIconRoots.clear()
      micButtonRoot?.unmount()
      handsFreeButtonRoot?.unmount()
      sendButtonRoot?.unmount()
      jumpLatestButtonRoot?.unmount()
      settingsTabsRoot?.unmount()
      overviewSettingsTabsRoot?.unmount()
      adminPasswordChangeRoot?.unmount()
      appearanceSettingsRoot?.unmount()
      videoStudioTabsRoot?.unmount()
      voiceInputModeRoot?.unmount()
      speechOutputModeRoot?.unmount()
      chatContextSettingsRoot?.unmount()
      approvalSettingsRoot?.unmount()
      voiceReadinessSettingsRoot?.unmount()
      settingsSectionHeadingRoots.forEach((root) => root.unmount())
      reviewThresholdSettingsRoot?.unmount()
      speakerEnrollmentPromptRoot?.unmount()
      speakerEnrollmentHintRoot?.unmount()
      profileAdminActionsRoot?.unmount()
      speakerEnrollmentToggleRoot?.unmount()
      speakerEnrollmentSelectorsRoot?.unmount()
      profileNameAfterRoot?.unmount()
      speakerRecordingLabelRoot?.unmount()
      voiceLibraryRoot?.unmount()
      videoLanguagesRoot?.unmount()
      speakerModelSettingsRoot?.unmount()
      speakerProfileListRoot?.unmount()
      adminProfileTargetRoot?.unmount()
      skillListRoot?.unmount()
      skillDownloadFormRoot?.unmount()
      outputDirectoriesFormRoot?.unmount()
      mcpServerFormRoot?.unmount()
      mcpServerListRoot?.unmount()
      modelCatalogFiltersRoot?.unmount()
      modelDiscoveryControlsRoot?.unmount()
      modelActivityRoot?.unmount()
      modelInventoryRoot?.unmount()
      conversationBookmarksRoot?.unmount()
      memoryHeaderRoot?.unmount()
      memoryComposerRoot?.unmount()
      memoryRecordsRoot?.unmount()
      responseLanguageInfoRoot?.unmount()
      composerInputRoot?.unmount()
      composerSubmitBridgeRoot?.unmount()
      chatJobPollerRoot?.unmount()
      voiceTranscriptionRoot?.unmount()
      storageProtectionRoot?.unmount()
      storageProtectionGateRoot?.unmount()
      storageProtectionGateElement?.remove()
      conversationHistoryRoot?.unmount()
      videoProjectsListRoot?.unmount()
      videoProjectSubmitBridgeRoot?.unmount()
      videoSetupContentRoot?.unmount()
      videoModeSelectorRoot?.unmount()
      newVideoPageRoot?.unmount()
      videoModeLabelRoot?.unmount()
      videoModeHintRoot?.unmount()
      videoDestinationRoot?.unmount()
      videoOutputControlsRoot?.unmount()
      videoAudioOptionsRoot?.unmount()
      videoAudioNoteRoot?.unmount()
      videoCharacterChoicesRoot?.unmount()
      videoProjectNameRoot?.unmount()
      videoPromptInputRoot?.unmount()
      videoCreateButtonLabelRoot?.unmount()
      videoPromptPreviewRoot?.unmount()
      videoStoryPlanActionsRoot?.unmount()
      videoStoryPlanContentRoot?.unmount()
      videoProjectsEmptyRoot?.unmount()
      studioMediaGroupRoots.forEach((root) => root.unmount())
      studioMediaGroupRoots.clear()
      studioBinRoot?.unmount()
      videoCharacterGalleryRoot?.unmount()
      videoCharacterDetailsRoot?.unmount()
      videoCharacterEditorRoot?.unmount()
      studioLibraryHeadingRoots.forEach((root) => root.unmount())
      studioLibraryHeadingRoots.clear()
      videoProjectLabelsObserver?.disconnect()
      videoProjectLabelRoots.forEach((root) => root.unmount())
      videoProjectLabelRoots.clear()
      videoProjectStatusRoots.forEach((root) => root.unmount())
      videoProjectStatusRoots.clear()
      videoProjectSubtitleRoots.forEach((root) => root.unmount())
      videoProjectSubtitleRoots.clear()
      videoProjectSectionUpdateRoots.forEach((root) => root.unmount())
      videoProjectSectionUpdateRoots.clear()
      videoProjectHistoryRoots.forEach((root) => root.unmount())
      videoProjectHistoryRoots.clear()
      videoProjectDeleteConfirmRoots.forEach((root) => root.unmount())
      videoProjectDeleteConfirmRoots.clear()
      videoProjectCancelRoots.forEach((root) => root.unmount())
      videoProjectCancelRoots.clear()
      videoProjectGenerateRoots.forEach((root) => root.unmount())
      videoProjectGenerateRoots.clear()
      videoProjectSelectRoots.forEach((root) => root.unmount())
      videoProjectSelectRoots.clear()
      videoProjectDeleteButtonRoots.forEach((root) => root.unmount())
      videoProjectDeleteButtonRoots.clear()
      messageToolbarObserver?.disconnect()
      assistantAvatarRoots.forEach((root) => root.unmount())
      assistantAvatarRoots.clear()
      messageToolbarRoots.forEach((root) => root.unmount())
      messageToolbarRoots.clear()
      messageWorkRoots.forEach((root) => root.unmount())
      messageWorkRoots.clear()
      userMessageRoots.forEach((root) => root.unmount())
      userMessageRoots.clear()
    }
  }, [portals])

  return <div className="tara-shell"><a className="skip-link" href="#mainContent">Skip to main content</a><WorkspaceMarkup /><WorkspacePortals store={portals} /></div>
}

export default App
