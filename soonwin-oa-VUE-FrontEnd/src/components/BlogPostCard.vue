<template>
  <article class="post-card">
    <!-- 头部：作者信息 + 删除/编辑 -->
    <div class="post-header">
      <div class="post-author">
        <div class="post-avatar" @click="showAvatarPreview = true" style="cursor:pointer">
          <img :src="`/api/posts/avatar/${post.author_id}`" class="w-full h-full object-cover" />
        </div>
        <div>
          <p class="post-author-name" style="cursor:pointer" @click="$emit('filter-author', post.author, blogDisplayName(post.author_id, post.author))">{{ blogDisplayName(post.author_id, post.author) }}</p>
          <p class="post-author-time">{{ formatTime(post.created_at) }}</p>
        </div>
      </div>
      <div v-if="showActions" class="post-header-actions">
        <button v-if="isAdmin && !readonly && (post.edit_version > 1)" class="post-icon-btn" title="编辑历史" @click="loadHistory">
          <el-icon :size="16"><Clock /></el-icon>
        </button>
        <button v-if="!post.is_deleted && !post.is_draft" class="post-icon-btn" :class="{ 'post-icon-btn-liked': post.is_favorited }"
                :title="post.is_favorited ? '取消收藏' : '收藏'" @click="$emit('toggle-favorite')">
          <el-icon :size="16"><StarFilled v-if="post.is_favorited" style="color:#e6a23c" /><Star v-else /></el-icon>
        </button>
        <button v-if="canEdit && !readonly" class="post-icon-btn" title="编辑" @click="$emit('edit')">
          <el-icon :size="16"><Edit /></el-icon>
        </button>
        <button v-if="canDelete" class="post-icon-btn post-icon-btn-danger" title="删除" @click="$emit('delete')">
          <el-icon :size="16"><Delete /></el-icon>
        </button>
      </div>
    </div>

    <!-- 内容 -->
    <div v-if="post.content" class="post-body">
      <p class="post-text">{{ post.content }}</p>
    </div>

    <!-- 转发来源 -->
    <div v-if="post.repost" class="post-repost">
      <div class="post-repost-header">
        <div class="post-repost-avatar">
          <el-icon :size="11" color="#3b82f6"><UserFilled /></el-icon>
        </div>
        <span class="post-repost-author">{{ blogDisplayName(post.repost.author_id, post.repost.author) }}</span>
        <span class="post-repost-time">{{ formatTime(post.repost.created_at) }}</span>
      </div>
      <p v-if="post.repost.content" class="post-repost-text">{{ post.repost.content }}</p>
    </div>

    <!-- 媒体区域 -->
    <div v-if="post.media && post.media.length > 0" class="post-media-wrapper">
      <!-- 展开模式 -->
      <div v-if="expandedIdx !== null" class="expanded-view">
        <div class="expanded-controls">
          <button @click="collapseExpand"><el-icon :size="14"><ArrowUp /></el-icon>收起</button>
          <div class="expanded-controls-right">
            <button @click="rotateExpanded"><el-icon :size="14"><Refresh /></el-icon>旋转</button>
            <button @click="openLightboxFromExpand"><el-icon :size="14"><ZoomIn /></el-icon>查看原图</button>
          </div>
        </div>
        <div class="expanded-media-wrap" :class="{ 'is-video': expandedMedia?.media_type === 'video' }"
             ref="expandWrapRef" style="touch-action: pan-y"
             @touchstart="onTouchStart" @touchmove="onTouchMove" @touchend="onTouchEnd">
          <div v-if="expandedIdx > 0" class="expand-nav-left" @click="prevExpanded"></div>
          <div v-if="expandedIdx < post.media.length - 1" class="expand-nav-right" @click="nextExpanded"></div>
          <div v-if="expandedIdx !== null && expandedMedia?.media_type !== 'video'" class="expand-nav-center" @click="collapseExpand"></div>
          <!-- 轮播轨道：所有媒体水平排列 -->
          <div class="carousel-track" :style="carouselStyle">
            <div v-for="(m, i) in post.media" :key="m.id" class="carousel-slide">
              <img v-if="m.media_type === 'image'"
                   :src="getMediaUrl(m.display_path || m.file_path)" alt=""
                   :style="{ transform: i === expandedIdx ? `rotate(${rotateDeg}deg)` : '' }" @click="handleExpandedImageClick(i)" />
              <div v-else class="video-rotate-wrap"
                   :style="{ transform: i === expandedIdx ? `rotate(${rotateDeg}deg)` : '' }">
                <video
                       :src="getMediaUrl(m.file_path)" controls
                       :poster="getMediaUrl(m.thumbnail_path)" playsinline
                       @click.stop />
              </div>
            </div>
          </div>
        </div>
      </div>
      <!-- 媒体缩略网格 -->
      <div v-else class="media-grid" :class="post.media.length === 1 ? 'media-grid-single' : ''">
        <div v-for="(media, index) in gridMedia" :key="media.id"
             class="media-item" @click="handleMediaClick(media, index)">
          <LazyImage v-if="media.media_type === 'image'"
               :src="getMediaUrl(media.thumbnail_path || media.file_path)"
               alt="" />
          <!-- 视频：pending/processing 显示转码中占位，success 才尝试播放 -->
          <video v-else-if="media.media_type === 'video' && media.compress_status !== 'pending' && media.compress_status !== 'processing'"
                 :src="getMediaUrl(media.file_path)" preload="metadata"
                 :poster="getMediaUrl(media.thumbnail_path)"
                 @error="($event.target as HTMLVideoElement).style.display='none'" />
          <div v-else-if="media.media_type === 'video'"
               class="media-placeholder">
            <el-icon :size="24"><VideoCamera /></el-icon>
            <span>转码中</span>
          </div>
          <span v-if="media.media_type === 'video'" class="video-badge">
            <el-icon :size="11"><VideoCamera /></el-icon>视频
          </span>
          <!-- 超过9张时，第9张位置叠加剩余数量蒙板 -->
          <div v-if="!gridExpanded && index === 8 && hiddenMediaCount > 0" class="media-more-overlay"
               @click.stop="gridExpanded = true">
            <span class="media-more-count">+{{ hiddenMediaCount }}</span>
            <span class="media-more-text">点击展开</span>
          </div>
        </div>
      </div>
      <!-- 展开剩余照片后的收起按钮 -->
      <button v-if="expandedIdx === null && gridExpanded && hiddenMediaCount > 0" class="media-collapse-btn" @click="gridExpanded = false">
        <el-icon :size="12"><ArrowUp /></el-icon>收起
      </button>
    </div>

    <!-- 功能条（草稿不显示） -->
    <div v-if="!post.is_draft" class="post-actions">
      <button class="post-action-btn" @click="showComments = !showComments">
        <el-icon :size="15"><ChatDotRound /></el-icon>
        <span>{{ post.comment_count || '留言' }}</span>
      </button>
      <button class="post-action-btn" :class="{ 'post-action-btn-liked': post.is_liked }"
              @click="$emit('toggle-like')"
              @mouseenter="onLikeEnter"
              @mouseleave="onLikeLeave">
        <svg class="like-svg" viewBox="0 0 24 24" width="16" height="16"
             stroke="currentColor" stroke-width="2" :fill="post.is_liked ? 'currentColor' : 'none'"
             stroke-linecap="round" stroke-linejoin="round">
          <path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3H14zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/>
        </svg>
        <span v-if="post.like_count" class="like-count">{{ post.like_count }}</span>
        <div v-if="likers.length > 0" v-show="showLikersTooltip" class="likers-tooltip">
          <div v-for="user in likers" :key="user.user_id" class="liker-row">
            <img :src="`/api/posts/avatar/${user.user_id}`" class="liker-avatar" />
            <span class="liker-name">{{ blogDisplayName(user.user_id, user.name) }}</span>
          </div>
        </div>
      </button>
    </div>

    <!-- 留言区 -->
    <BlogCommentSection
      v-if="showComments"
      :post-id="post.id"
      :current-user-id="currentUserId"
      :readonly="readonly"
      @comment-added="post.comment_count++"
    />

    <!-- 编辑历史对话框 -->
    <el-dialog v-if="isAdmin && historyVisible" v-model="historyVisible"
               title="编辑历史" width="750px" destroy-on-close top="2vh"
               :close-on-click-modal="true" @touchmove.stop>
      <div v-if="loadingHistory" class="history-loading">
        <el-icon class="is-loading" :size="28"><Loading /></el-icon>
        <p>加载中...</p>
      </div>
      <div v-else class="history-body" @touchmove.stop>
        <div v-if="editHistories.length === 0 && !post.content && (!post.media || post.media.length === 0)" class="history-empty">暂无编辑历史</div>
        <!-- 历史版本：复用 BlogPostCard 展示 -->
        <div v-for="h in editHistories" :key="h.id" class="history-card">
          <div class="history-card-bar">
            <span class="history-badge">版本 {{ h.version }}</span>
            <span class="history-card-editor">{{ h.edited_by }}</span>
            <span class="history-card-time">{{ h.created_at }}</span>
          </div>
          <div class="history-post-wrap">
            <div v-if="h.content" class="post-content-inner"><p>{{ h.content }}</p></div>
            <div v-if="h.media_snapshot" class="post-media-wrapper">
              <div class="media-grid" :class="parseMediaSnapshot(h.media_snapshot).length === 1 ? 'media-grid-single' : ''">
                <div v-for="(m, mi) in getHistoryGridMedia(h)" :key="mi" class="media-item"
                     @click="handleHistoryMediaClick(m, parseMediaSnapshot(h.media_snapshot), mi)">
                  <img v-if="m.media_type === 'image'" :src="getMediaUrl(m.thumbnail_path || m.file_path)" alt="" loading="lazy" />
                  <video v-else-if="m.compress_status !== 'pending'" :src="getMediaUrl(m.file_path)" preload="metadata" :poster="getMediaUrl(m.thumbnail_path)" />
                  <div v-else class="media-placeholder"><el-icon :size="20"><VideoCamera /></el-icon><span>转码中</span></div>
                  <div v-if="!historyGridExpanded.has(h.id) && mi === 8 && getHistoryHiddenCount(h) > 0" class="media-more-overlay"
                       @click.stop="historyGridExpanded.add(h.id)">
                    <span class="media-more-count">+{{ getHistoryHiddenCount(h) }}</span>
                    <span class="media-more-text">点击展开</span>
                  </div>
                </div>
              </div>
              <button v-if="historyGridExpanded.has(h.id) && getHistoryHiddenCount(h) > 0" class="media-collapse-btn"
                      @click="historyGridExpanded.delete(h.id)">
                <el-icon :size="12"><ArrowUp /></el-icon>收起
              </button>
            </div>
          </div>
        </div>
      </div>
    </el-dialog>
  </article>

  <!-- 头像预览 -->
  <teleport to="body">
    <div v-if="showAvatarPreview" class="avatar-overlay" @click="showAvatarPreview = false">
      <img :src="`/api/posts/avatar/${post.author_id}`" class="avatar-preview-img" />
    </div>
  </teleport>

  <!-- 全屏查看模式（移动端） -->
  <teleport to="body">
    <div v-if="fullscreenVisible" class="fs-overlay" @touchstart="onFsTouchStart" @touchmove="onFsTouchMove" @touchend="onFsTouchEnd">
      <div class="fs-counter">{{ fullscreenIdx + 1 }} / {{ post.media?.length || 1 }}</div>
      <button class="fs-close" @click="exitFullscreen"><el-icon :size="22"><Close /></el-icon></button>
      <div class="fs-track-wrap">
        <div class="fs-track" :style="fsCarouselStyle">
          <div v-for="(m, i) in post.media" :key="m.id" class="fs-slide">
            <img v-if="m.media_type === 'image'"
                 :src="getMediaUrl(m.display_path || m.file_path)" class="fs-img" @click="exitFullscreen" />
            <video v-else
                   :src="getMediaUrl(m.file_path)" :controls="i === fullscreenIdx"
                   class="fs-video" :poster="getMediaUrl(m.thumbnail_path)" playsinline />
          </div>
        </div>
      </div>
    </div>
  </teleport>
</template>

<script setup lang="ts">
import { blogDisplayName } from '@/utils/blogDisplayName'
import { ref, computed, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { UserFilled, Edit, Delete, VideoCamera, Star, StarFilled, ChatDotRound, Clock, Loading, Close, ArrowUp, Refresh, ZoomIn } from '@element-plus/icons-vue'
import type { BlogPost, BlogEditHistory } from '@/types/blog'
import { getMediaUrl, getEditHistory, getPostLikes } from '@/api/blog'
import { getCurrentUserRole, getCurrentUserEmpId } from '@/utils/authUtils'
import BlogCommentSection from './BlogCommentSection.vue'
import LazyImage from './LazyImage.vue'

const props = defineProps<{ post: BlogPost; showActions?: boolean; readonly?: boolean }>()
const emit = defineEmits<{
  (e: 'edit'): void; (e: 'delete'): void; (e: 'toggle-like'): void; (e: 'toggle-favorite'): void
  (e: 'media-click', media: any, index: number, mediaList?: any[]): void
  (e: 'filter-author', author: string, displayName: string): void
}>()

const showComments = ref(false)
const showAvatarPreview = ref(false)
const historyVisible = ref(false)
const editHistories = ref<BlogEditHistory[]>([])
const loadingHistory = ref(false)

// 点赞悬停
const likers = ref<{ user_id: string; name: string }[]>([])
const showLikersTooltip = ref(false)
let likersLoaded = false
let likeLeaveTimer: ReturnType<typeof setTimeout> | null = null

async function loadLikers(force = false) {
  if (!force && likersLoaded) return
  try {
    const res: any = await getPostLikes(props.post.id)
    if (Array.isArray(res)) likers.value = res
    likersLoaded = true
  } catch { /* ignore */ }
}

// 点赞数量变化时（点赞/取消后）重新加载点赞列表
watch(() => props.post.like_count, () => {
  likersLoaded = false
  loadLikers(true)
})

function onLikeEnter() {
  if (likeLeaveTimer) { clearTimeout(likeLeaveTimer); likeLeaveTimer = null }
  loadLikers() // 首次 hover 加载，后续从缓存读取
  showLikersTooltip.value = true
}

function onLikeLeave() {
  likeLeaveTimer = setTimeout(() => {
    showLikersTooltip.value = false
  }, 200)
}

const expandedIdx = ref<number | null>(null)
const rotateDeg = ref(0)
const expandWrapRef = ref<HTMLElement | null>(null)
const videoTimeMap = new Map<number, number>()
const directClickExpand = ref(false)
const fullscreenVisible = ref(false)
const fullscreenIdx = ref(0)
const fsTouchStartX = ref(0)
const fsTouchLastX = ref(0)
const fsSwipeOffset = ref(0)
const fsSwipeOffsetY = ref(0)

// 监听 expandedIdx 变化：切换前保存进度，切换后恢复进度
  watch(expandedIdx, (newIdx, oldIdx) => {
    // 暂停所有视频（用 DOM 查询）
    document.querySelectorAll('.carousel-slide video').forEach(v => (v as HTMLVideoElement).pause())
    if (newIdx !== null) {
      nextTick(() => {
        // 用 DOM 查询找当前展开的视频（v-for 内 ref 不可靠）
        const videos = document.querySelectorAll('.carousel-slide video')
        const el = videos[newIdx] as HTMLVideoElement | undefined
        if (el) {
          if (videoTimeMap.has(newIdx)) el.currentTime = videoTimeMap.get(newIdx)!
          if (directClickExpand.value) el.play().catch(() => {})
        }
        directClickExpand.value = false
      })
    }
  })

const expandedMedia = computed(() => {
  if (expandedIdx.value === null || !props.post.media) return null
  return props.post.media[expandedIdx.value] || null
})

const isAdmin = computed(() => getCurrentUserRole() === 'admin')
const currentUserId = computed(() => getCurrentUserEmpId() || '')
const canEdit = computed(() => isAdmin.value || props.post.author_id === currentUserId.value)
const canDelete = computed(() => isAdmin.value || props.post.author_id === currentUserId.value)

// ===== 缩略网格展开（超过9张时第9张叠加 +N 蒙板，点击展开剩余照片） =====
const gridExpanded = ref(false)
const hiddenMediaCount = computed(() => Math.max(0, (props.post.media?.length || 0) - 9))
const gridMedia = computed(() => {
  const medias = props.post.media || []
  if (gridExpanded.value || medias.length <= 9) return medias
  return medias.slice(0, 9)
})
// 切换博文时重置展开状态
watch(() => props.post.id, () => { gridExpanded.value = false })

// 编辑历史网格：按版本 id 记录展开状态
const historyGridExpanded = ref(new Set<number>())
function getHistoryGridMedia(h: BlogEditHistory) {
  const medias = parseMediaSnapshot(h.media_snapshot)
  if (historyGridExpanded.value.has(h.id)) return medias
  return medias.length > 9 ? medias.slice(0, 9) : medias
}
function getHistoryHiddenCount(h: BlogEditHistory) {
  return Math.max(0, parseMediaSnapshot(h.media_snapshot).length - 9)
}

function handleMediaClick(media: any, index: number) {
  // 视频转码中/待处理时点击给出明确提示，而非静默忽略
  if (media.compress_status === 'pending' || media.compress_status === 'processing') {
    ElMessage({
      message: '视频转码处理中，处理完成后自动恢复正常使用',
      type: 'info',
      duration: 3000,
    })
    return
  }
  // 统一先展开模式查看（图片和视频均适用），点击"查看原图"再进灯箱
  if (expandedIdx.value === index) { collapseExpand() }
  else { expandMedia(index, true) }
}

function expandMedia(index: number, fromClick = false) { expandedIdx.value = index; rotateDeg.value = 0; swipeOffset.value = 0; directClickExpand.value = fromClick }
function collapseExpand() {
  document.querySelectorAll('.carousel-slide video').forEach(v => (v as HTMLVideoElement).pause())
  expandedIdx.value = null; rotateDeg.value = 0
}
function prevExpanded() { if (expandedIdx.value !== null && expandedIdx.value > 0) expandMedia(expandedIdx.value - 1) }
function nextExpanded() { if (expandedIdx.value !== null && props.post.media && expandedIdx.value < props.post.media.length - 1) expandMedia(expandedIdx.value + 1) }

// 轮播式滑动
let touchStartX = 0
let touchLastX = 0
const swipeOffset = ref(0)
const swipeAnimating = ref(false)

const fsCarouselStyle = computed(() => {
  const idx = fullscreenIdx.value || 0
  const total = props.post.media?.length || 1
  const base = -idx * 100
  const vw = window.innerWidth || 375
  const offsetPercent = vw > 0 ? (fsSwipeOffset.value / vw) * 100 : 0
  const translateX = base + offsetPercent
  const translateY = fsSwipeOffsetY.value
  const trans = (fsSwipeOffset.value === 0 && fsSwipeOffsetY.value === 0) ? 'transform 0.3s ease' : 'none'
  return { transform: `translate(${translateX}%, ${translateY}px)`, transition: trans }
})

const carouselStyle = computed(() => {
  const idx = expandedIdx.value || 0
  const total = props.post.media?.length || 1
  const base = -idx * 100
  const w = expandWrapRef.value?.clientWidth || 300
  const offsetPercent = w > 0 ? (swipeOffset.value / w) * 100 : 0
  const translateX = base + offsetPercent
  const transition = swipeOffset.value === 0 ? 'transform 0.3s ease' : 'none'
  return {
    transform: `translateX(${translateX}%)`,
    transition,
  }
})

function onTouchStart(e: TouchEvent) {
  if (swipeAnimating.value) return
  touchStartX = e.touches[0].clientX
  touchLastX = touchStartX
  swipeOffset.value = 0
}
function onTouchMove(e: TouchEvent) {
  touchLastX = e.touches[0].clientX
  const diff = touchLastX - touchStartX
  const total = props.post.media?.length || 1
  const atStart = expandedIdx.value === 0 && diff > 0
  const atEnd = expandedIdx.value === total - 1 && diff < 0
  swipeOffset.value = (atStart || atEnd) ? diff * 0.35 : diff
}
function onTouchEnd(_e: TouchEvent) {
  const diff = touchLastX - touchStartX
  const threshold = 50
  swipeAnimating.value = true
  if (diff < -threshold) { nextExpanded() }
  else if (diff > threshold) { prevExpanded() }
  swipeOffset.value = 0
  setTimeout(() => { swipeAnimating.value = false }, 350)
}
function rotateExpanded() {
  rotateDeg.value += 90
  const wrap = expandWrapRef.value
  const el = wrap?.querySelector('img') || wrap?.querySelector('video')
  if (!wrap || !el) return
  wrap.style.minHeight = wrap.getBoundingClientRect().height + 'px'
  requestAnimationFrame(() => {
    if ((rotateDeg.value % 360) === 90 || (rotateDeg.value % 360) === 270) {
      wrap.style.minHeight = el.getBoundingClientRect().width + 'px'
    } else {
      wrap.style.minHeight = '150px'
    }
  })
}

function handleExpandedImageClick(index: number) {
  if (window.innerWidth > 768) { collapseExpand(); return }
  enterFullscreen(index)
}
function enterFullscreen(index: number) {
  if (window.innerWidth > 768) return // 桌面端仍用灯箱
  fullscreenIdx.value = index
  fsSwipeOffsetY.value = 0 // 复位偏移
  fullscreenVisible.value = true
  document.body.style.overflow = 'hidden'
}

function exitFullscreen() {
  fullscreenVisible.value = false
  document.querySelectorAll('.fs-video').forEach(v => (v as HTMLVideoElement).pause())
  fsSwipeOffsetY.value = 0
  document.body.style.overflow = ''
}

function handleFsVideoClick(e: Event) {
  const vid = e.currentTarget as HTMLVideoElement
  if (!vid) return
  if (vid.paused) { vid.play().catch(() => {}) }
  else { vid.pause() }
}

// 全屏滑动
const fsTouchStartY = ref(0)
const fsTouchLastY = ref(0)
function onFsTouchStart(e: TouchEvent) { fsTouchStartX.value = e.touches[0].clientX; fsTouchStartY.value = e.touches[0].clientY; fsTouchLastX.value = fsTouchStartX.value; fsTouchLastY.value = fsTouchStartY.value; fsSwipeOffset.value = 0; fsSwipeOffsetY.value = 0 }
function onFsTouchMove(e: TouchEvent) {
  fsTouchLastX.value = e.touches[0].clientX
  fsTouchLastY.value = e.touches[0].clientY
  const diffX = fsTouchLastX.value - fsTouchStartX.value
  const diffY = fsTouchLastY.value - fsTouchStartY.value
  // 如果纵向滑动明显，阻止页面滚动
  if (Math.abs(diffX) > 10 || Math.abs(diffY) > 10) e.preventDefault()
  // 纵向跟手偏移（弹性系数0.4）
  fsSwipeOffsetY.value = diffY * 0.4
  const total = props.post.media?.length || 1
  const atStart = fullscreenIdx.value === 0 && diffX > 0
  const atEnd = fullscreenIdx.value === total - 1 && diffX < 0
  fsSwipeOffset.value = (atStart || atEnd) ? diffX * 0.35 : diffX
}
function onFsTouchEnd() {
  const diffX = fsTouchLastX.value - fsTouchStartX.value
  const diffY = fsTouchLastY.value - fsTouchStartY.value
  const absX = Math.abs(diffX)
  // 下划 > 80px 关闭全屏（用过渡动画）
  if (diffY > 80 && Math.abs(diffY) > absX) {
    fsSwipeOffsetY.value = 600
    setTimeout(() => exitFullscreen(), 250)
    return
  }
  fsSwipeOffsetY.value = 0
  if (absX > 50) {
    // 水平滑动切换
    if (diffX < -50 && fullscreenIdx.value < (props.post.media?.length || 1) - 1) fullscreenIdx.value++
    else if (diffX > 50 && fullscreenIdx.value > 0) fullscreenIdx.value--
  }
  fsSwipeOffset.value = 0
}
function openLightboxFromExpand() {
  if (expandedIdx.value !== null) {
    if (window.innerWidth <= 768) {
      // 移动端：打开全屏模式（而非灯箱）
      enterFullscreen(expandedIdx.value)
    } else {
      const i = expandedIdx.value; collapseExpand(); emit('media-click', props.post.media![i], i)
    }
  }
}

function handleHistoryMediaClick(media: any, historyMedias: any[], index: number) {
  const validMedias = historyMedias.filter((m: any) => m.media_type === 'image' || (m.media_type === 'video' && m.compress_status !== 'pending'))
  const lightboxIndex = validMedias.findIndex((m: any) => m.file_path === media.file_path)
  if (lightboxIndex >= 0) emit('media-click', media, lightboxIndex, validMedias as any)
}

async function loadHistory() {
  historyVisible.value = true; loadingHistory.value = true
  try { const res: any = await getEditHistory(props.post.id); if (res?.history) editHistories.value = res.history }
  catch { ElMessage.error('加载编辑历史失败') }
  finally { loadingHistory.value = false }
}

function parseMediaSnapshot(snapshot: string): any[] { try { return JSON.parse(snapshot) || [] } catch { return [] } }

function formatTime(dateStr: string): string {
  if (!dateStr) return ''
  const date = new Date(dateStr.replace(/-/g, '/')); const now = new Date()
  const diff = (now.getTime() - date.getTime()) / 1000
  if (diff < 60) return '刚刚'
  if (diff < 3600) return `${Math.floor(diff / 60)}分钟前`
  if (diff < 86400) return `${Math.floor(diff / 3600)}小时前`
  const pad = (n: number) => String(n).padStart(2, '0'); const time = `${pad(date.getHours())}:${pad(date.getMinutes())}`
  const yesterday = new Date(now); yesterday.setDate(yesterday.getDate() - 1)
  if (date.toDateString() === yesterday.toDateString()) return `昨天 ${time}`
  if (date.getFullYear() === now.getFullYear()) return `${date.getMonth() + 1}月${date.getDate()}日 ${time}`
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${time}`
}

defineExpose({ loadHistory })
</script>

<style scoped>
/* ===== 卡片 ===== */
.post-card {
  background: #fff;
  border-radius: 12px;
  box-shadow: 0 1px 3px rgba(0,0,0,0.1);
  margin-bottom: 24px;
  transition: transform 0.2s, box-shadow 0.2s;
}
.post-card:hover { box-shadow: 0 8px 25px rgba(0,0,0,0.1); }

/* ===== 头部 ===== */
.post-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 16px 8px 16px;
}
.post-author { display: flex; align-items: center; gap: 12px; }
.post-avatar {
  width: 40px; height: 40px; border-radius: 50%;
  background: #eff6ff; display: flex; align-items: center; justify-content: center;
  overflow: hidden; flex-shrink: 0;
}
.post-author-name { font-weight: 500; color: #1f2937; font-size: 15px; margin: 0; }
.post-author-time { font-size: 12px; color: #9ca3af; margin: 2px 0 0 0; }
.post-header-actions { display: flex; gap: 4px; }

/* ===== 内容 ===== */
.post-body { padding: 0 16px 12px 68px; }
.post-text { color: #1f2937; white-space: pre-wrap; word-break: break-word; font-size: 15px; line-height: 1.6; margin: 0; }

/* ===== 转发 ===== */
.post-repost {
  margin: 0 16px 12px 16px; padding: 12px;
  background: #f9fafb; border-radius: 8px; border: 1px solid #f3f4f6;
}
.post-repost-header { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.post-repost-avatar {
  width: 20px; height: 20px; border-radius: 50%; background: #eff6ff;
  display: flex; align-items: center; justify-content: center; overflow: hidden;
}
.post-repost-author { font-size: 12px; font-weight: 500; color: #374151; }
.post-repost-time { font-size: 12px; color: #9ca3af; }
.post-repost-text { font-size: 14px; color: #4b5563; white-space: pre-wrap; margin: 4px 0 0 0; }

/* ===== 功能条按钮 ===== */
.post-actions {
  display: flex;
  align-items: center;
  border-top: 1px solid #f9fafb;
  color: #9ca3af;
  font-size: 14px;
}
.post-action-btn {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 10px 0;
  background: none;
  border: none;
  cursor: pointer;
  color: inherit;
  font-size: inherit;
  transition: color 0.2s;
  position: relative;
}
.post-action-btn:hover { color: #4b5563; }
.post-action-btn-liked { color: #e6a23c !important; }
.post-action-btn:disabled { opacity: 0.5; cursor: default; }

.like-svg { flex-shrink: 0; }
.like-count { font-size: 13px; line-height: 1; }

.likers-tooltip {
  position: absolute;
  bottom: 100%;
  left: 50%;
  transform: translateX(-50%);
  z-index: 300;
  margin-bottom: 6px;
  background: #fff;
  border-radius: 10px;
  box-shadow: 0 4px 16px rgba(0,0,0,0.12);
  padding: 8px 0;
  min-width: 120px;
  max-height: 180px;
  overflow-y: auto;
}
.liker-row {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 14px;
  white-space: nowrap;
}
.liker-row:hover { background: #f3f4f6; }
.liker-avatar {
  width: 20px; height: 20px; border-radius: 50%;
  object-fit: cover; flex-shrink: 0;
}
.liker-name { font-size: 13px; color: #374151; }

.post-icon-btn {
  padding: 8px;
  background: none;
  border: none;
  border-radius: 8px;
  cursor: pointer;
  color: #9ca3af;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: color 0.2s, background 0.2s;
}
.post-icon-btn:hover { color: #3b82f6; background: #f3f4f6; }
.post-icon-btn-liked { color: #e6a23c; }
.post-icon-btn-danger:hover { color: #ef4444; }

/* ===== 媒体网格 ===== */
.post-media-wrapper { padding: 0 16px 12px 16px; }
.media-grid { display: grid; gap: 10px; grid-template-columns: 1fr 1fr 1fr; }
.media-grid-single { grid-template-columns: 1fr; }
.media-item {
  position: relative; overflow: hidden;
  border-radius: 8px; cursor: pointer;
  border: 1px solid rgba(0,0,0,0.08);
}
.media-item img, .media-item video {
  width: 100%; height: 200px; object-fit: cover; display: block;
}
/* LazyImage 根元素也占满网格单元（Vue3 scoped CSS 可穿透子组件根元素） */
.media-item :deep(.lazy-img-wrapper) {
  width: 100%; height: 200px; display: block;
}
.media-placeholder {
  width: 100%; height: 200px; display: flex;
  flex-direction: column; align-items: center; justify-content: center;
  background: #f3f4f6; color: #9ca3af; font-size: 12px; gap: 4px;
}
.video-badge {
  position: absolute; right: 6px; bottom: 6px;
  background: rgba(0,0,0,0.65); color: #fff; font-size: 11px;
  padding: 2px 6px; border-radius: 4px;
  display: flex; align-items: center; gap: 3px; pointer-events: none;
}
/* 超过9张时叠加在第9张上的剩余数量蒙板 */
.media-more-overlay {
  position: absolute; inset: 0; z-index: 2;
  background: rgba(0,0,0,0.55);
  display: flex; flex-direction: column; align-items: center; justify-content: center;
  gap: 2px; color: #fff; cursor: pointer;
  transition: background 0.2s;
}
.media-more-overlay:hover { background: rgba(0,0,0,0.7); }
.media-more-count { font-size: 24px; font-weight: 600; line-height: 1.2; }
.media-more-text { font-size: 11px; opacity: 0.85; }
/* 展开剩余照片后的收起按钮 */
.media-collapse-btn {
  margin-top: 10px; width: 100%; padding: 8px 0;
  background: #f3f4f6; color: #6b7280; border: none; border-radius: 8px;
  font-size: 13px; cursor: pointer;
  display: flex; align-items: center; justify-content: center; gap: 3px;
}
.media-collapse-btn:hover { background: #e5e7eb; color: #374151; }

/* ===== 展开模式 ===== */
.expanded-view {
  background: #f3f4f6;
  border-radius: 8px;
}
.expanded-controls {
  display: flex; align-items: center; justify-content: space-between;
  padding: 6px 10px; background: rgba(0,0,0,0.05); border-radius: 8px 8px 0 0;
}
.expanded-controls button {
  padding: 5px 12px; font-size: 12px; border-radius: 6px;
  border: 1px solid #d1d5db; background: #fff; cursor: pointer;
  display: flex; align-items: center; gap: 3px;
}
.expanded-controls button:hover { background: #e5e7eb; }
.expanded-controls-right { display: flex; gap: 8px; }
.expanded-media-wrap {
  position: relative; display: flex; align-items: center; justify-content: center;
  min-height: 150px; overflow: hidden;
}
.expanded-media-wrap img { max-width: 100%; max-height: 85vh; object-fit: contain; }
.expanded-media-wrap video { max-width: 100%; max-height: 85vh; }

/* 轮播 */
.carousel-track { display: flex; width: 100%; align-items: center; }
.carousel-slide { flex: 0 0 100%; display: flex; align-items: center; justify-content: center; }
.carousel-slide img { max-width: 100%; max-height: 85vh; object-fit: contain; transition: transform 0.3s; }
.carousel-slide video { max-width: 100%; max-height: 85vh; }
.video-rotate-wrap { display: flex; align-items: center; justify-content: center; max-width: 100%; max-height: 85vh; transition: transform 0.3s; }
.video-rotate-wrap video { max-width: 85vh; max-height: 85vw; }

.expanded-media-wrap video { max-width: 100%; max-height: 85vh; }
.expand-nav-left, .expand-nav-right {
  position: absolute; top: 0; bottom: 0; width: 33.33%; z-index: 2;
}
.expand-nav-left {
  left: 0;
  cursor: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='32' viewBox='0 0 24 24'%3E%3Cpolyline points='16,4 8,12 16,20' fill='none' stroke='%23666' stroke-width='2'/%3E%3C/svg%3E") 16 16, w-resize;
}
.expand-nav-right {
  right: 0;
  cursor: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='32' height='32' viewBox='0 0 24 24'%3E%3Cpolyline points='8,4 16,12 8,20' fill='none' stroke='%23666' stroke-width='2'/%3E%3C/svg%3E") 16 16, e-resize;
}
.expand-nav-center {
  position: absolute; top: 0; bottom: 0; left: 33.33%; right: 33.33%;
  z-index: 2; cursor: zoom-out;
}
/* 视频展开时底部留空间给控制栏 */
.is-video .expand-nav-left,
.is-video .expand-nav-right,
.is-video .expand-nav-center {
  bottom: 64px;
}

/* ===== 编辑历史 ===== */
.history-loading { text-align: center; padding: 40px 0; color: #9ca3af; }
.history-body { max-height: 65vh; overflow-y: auto; display: flex; flex-direction: column; gap: 16px; padding: 4px 0; }
.history-card { background: #f9fafb; border-radius: 10px; padding: 14px 16px; }
.history-card.current { background: #f0fdf4; border: 1px solid #dcfce7; }
.history-card-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 10px; flex-wrap: wrap; }
.history-badge { font-size: 11px; padding: 2px 8px; border-radius: 4px; background: #e5e7eb; color: #6b7280; font-weight: 500; }
.history-badge-current { background: #22c55e; color: #fff; }
.history-card-time { font-size: 11px; color: #9ca3af; margin-left: auto; }
.history-card-editor { font-size: 11px; color: #6b7280; }
.history-card-text { white-space: pre-wrap; word-break: break-word; line-height: 1.6; font-size: 14px; color: #1f2937; }
.history-empty { text-align: center; padding: 20px; color: #9ca3af; font-size: 14px; }
.history-post-wrap { padding: 0; }
.history-post-wrap .post-content-inner { padding: 0 0 8px 0; }
.history-post-wrap .post-content-inner p { color: #1f2937; white-space: pre-wrap; word-break: break-word; font-size: 14px; line-height: 1.6; margin: 0; }
.history-post-wrap .post-media-wrapper { padding: 0; }

/* ===== 响应式 ===== */
@media (max-width: 768px) {
  .media-grid { gap: 10px; }
  .media-item img, .media-item video, .media-item :deep(.lazy-img-wrapper), .media-placeholder { height: auto; aspect-ratio: 1; max-height: 200px; min-height: 80px; }
  .media-placeholder { width: 100%; }
  .history-body { max-height: 55vh; }
  .history-card { padding: 10px; }
  .history-post-wrap .media-grid { gap: 6px; }
  .expand-nav-left, .expand-nav-right { width: 25%; }
  .expand-nav-center { display: none; }
}
@media (max-width: 640px) {
  .media-grid { grid-template-columns: 1fr 1fr !important; }
}

/* ===== 全屏查看 ===== */
.fs-overlay {
  position: fixed; inset: 0; z-index: 10001; background: #000;
  display: flex; align-items: center; justify-content: center;
}
.fs-close {
  position: absolute; top: 16px; right: 16px; z-index: 10;
  width: 40px; height: 40px; border-radius: 50%;
  background: rgba(0,0,0,0.4); border: none; color: #fff;
  display: flex; align-items: center; justify-content: center;
  cursor: pointer;
}
.fs-track-wrap { width: 100vw; height: 100vh; overflow: hidden; }
.fs-track { display: flex; height: 100%; align-items: center; }
.fs-slide { flex: 0 0 100vw; display: flex; align-items: center; justify-content: center; height: 100%; }
.fs-img { max-width: 100%; max-height: 100%; object-fit: contain; }
.fs-video { max-width: 100%; max-height: 100%; }

/* 全屏计数器 */
.fs-counter {
  position: absolute; top: 20px; left: 50%; transform: translateX(-50%);
  z-index: 10; color: #fff; font-size: 14px; background: rgba(0,0,0,0.4);
  padding: 4px 14px; border-radius: 12px;
}

/* 头像预览 */
.avatar-overlay {
  position: fixed; inset: 0; z-index: 10002;
  background: rgba(0,0,0,0.6);
  display: flex; align-items: center; justify-content: center;
  cursor: zoom-out;
}
.avatar-preview-img {
  width: 200px; height: 200px; border-radius: 50%;
  object-fit: cover; border: 4px solid #fff;
  box-shadow: 0 8px 30px rgba(0,0,0,0.3);
}

</style>
