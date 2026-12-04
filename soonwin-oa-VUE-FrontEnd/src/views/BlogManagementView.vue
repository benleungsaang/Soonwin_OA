<template>
  <div class="blog-page">
    <CommonHeader title="工作记录" />

    <div class="blog-container">
      <!-- 工具栏标签 -->
      <div class="blog-tabs">
        <button v-for="tab in tabs" :key="tab.key" @click="switchTab(tab.key)"
          class="blog-tab" :class="{ active: activeTab === tab.key }">
          {{ tab.label }}
        </button>
      </div>

      <!-- 发布框（内联） -->
      <div v-if="activeTab === 'published'" class="publish-box" :class="{ 'drag-over': publishDragOver }"
        @dragover.prevent="publishDragOver = true"
        @dragleave.prevent="publishDragOver = false"
        @drop.prevent="onPublishDrop">
        <div class="flex gap-3">
          <div class="w-10 h-10 rounded-full bg-blue-50 flex items-center justify-center flex-shrink-0 overflow-hidden cursor-pointer relative group" @click="triggerAvatarUpload" title="点击更换头像">
            <img :src="avatarUrl" class="w-full h-full object-cover" />
            <div class="absolute inset-0 bg-black/30 flex items-center justify-center opacity-0 group-hover:opacity-100 transition-opacity rounded-full">
              <el-icon :size="14" color="#fff"><Camera /></el-icon>
            </div>
          </div>
          <input ref="avatarInputRef" type="file" accept="image/*" hidden @change="onAvatarSelected" />
          <div class="flex-1">
            <textarea ref="publishTextareaRef" v-model="publishContent" placeholder="记录工作点滴..." rows="3"
              class="publish-textarea"
              @paste="onPublishPaste" />
            <!-- 媒体预览 -->
            <div v-if="publishFiles.length > 0" class="flex flex-wrap gap-2 mt-2">
              <div v-for="(f, i) in publishFiles" :key="i" class="publish-preview-item">
                <img v-if="f.type === 'image'" :src="f.url" class="w-full h-full object-cover" />
                <video v-else :src="f.url" class="w-full h-full object-cover" />
                <button class="publish-preview-remove" @click="removePublishFile(i)">&times;</button>
              </div>
            </div>
            <div v-if="uploadProgress > 0" class="upload-progress-wrap mt-2">
              <div class="upload-progress-bar">
                <div class="upload-progress-fill" :style="{ width: uploadProgress + '%' }"></div>
              </div>
              <span class="upload-progress-text">{{ uploadProgress }}%</span>
            </div>
            <div class="flex items-center justify-between pt-3 border-t border-gray-100 mt-2">
              <div class="flex gap-2 items-center">
                <label class="publish-upload-btn">
                  <el-icon :size="16"><PictureFilled /></el-icon><span class="text-sm ml-1">多媒体</span>
                  <input type="file" accept="image/*,video/*" multiple hidden @change="onPublishMediaSelect" />
                </label>
                <button class="publish-emoji-btn" @click="publishEmojiVisible = !publishEmojiVisible">
                  🙂
                </button>
                <div ref="publishEmojiWrapperRef" class="emoji-wrapper">
                  <emoji-picker
                    v-if="publishEmojiVisible"
                    class="emoji-picker"
                    @emoji-click="handlePublishEmoji"
                  />
                </div>
              </div>
              <div class="flex gap-2">
                <button v-if="publishContent.trim() || publishFiles.length > 0" class="publish-draft-btn" :disabled="publishing" @click="handleSaveDraft">保存草稿</button>
                <button class="publish-submit-btn" :disabled="publishing" @click="handlePublish">
                  {{ publishing ? '发布中...' : '发布' }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 搜索栏 -->
      <div v-if="activeTab !== 'deleted'" class="search-box">
        <el-icon :size="16" color="#9ca3af" class="search-icon"><Search /></el-icon>
        <input v-model="searchKeyword" :placeholder="searchPlaceholder" @keyup.enter="onSearchEnter"
          class="search-input" />
        <span v-if="filterAuthor" class="filter-tag">
          作者: {{ filterAuthorDisplay }} <button @click="clearFilterAuthor" class="filter-tag-close">&times;</button>
        </span>
        <button v-if="searchKeyword || filterAuthor" class="search-clear-btn" @click="handleClearSearch">
          清除
        </button>
      </div>

      <!-- 博文列表 -->
      <div v-loading="loading" class="blog-feed">
        <template v-if="posts.length > 0">
          <BlogPostCard
            v-for="post in posts" :key="post.id" :post="post" :show-actions="true"
            :readonly="activeTab === 'deleted'"
            @edit="openEditDialog(post)"
            @delete="handleDelete(post)"
            @toggle-like="handleToggleLike(post)"
            @toggle-favorite="handleToggleFavorite(post)"
            @filter-author="onFilterAuthor"
            @media-click="handleMediaClick" />

          <!-- 无限滚动哨兵：距底部 600px 触发加载下一页 -->
          <div v-if="hasMore" ref="sentinelRef" class="scroll-sentinel">
            <span v-if="isLoadingMore" class="scroll-loading">加载中…</span>
          </div>
        </template>
        <el-empty v-else-if="!loading" :description="emptyText" />
      </div>
    </div>

    <!-- 编辑对话框 -->
    <BlogCreateDialog v-model:visible="showCreateDialog" :post="editingPost"
      @saved="onPostSaved" @draft-saved="onDraftSaved" />

    <!-- 媒体 Lightbox -->
    <BlogMediaLightbox v-model:visible="showLightbox" :media-list="lightboxMediaList"
      :initial-index="lightboxIndex" />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, nextTick, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, PictureFilled, VideoCamera, UserFilled, Camera } from '@element-plus/icons-vue'
import 'emoji-picker-element'
import CommonHeader from '@/components/CommonHeader.vue'
import BlogPostCard from '@/components/BlogPostCard.vue'
import BlogCreateDialog from '@/components/BlogCreateDialog.vue'
import BlogMediaLightbox from '@/components/BlogMediaLightbox.vue'
import type { BlogPost, BlogMedia } from '@/types/blog'
import {
  getPosts, getDraft, deletePost, deleteDraft, toggleLike,
  getDeletedPosts, restorePost, permanentDeletePosts,
  uploadSingleFile, createPostFromUploaded, saveDraftFromUploaded,
} from '@/api/blog'
import type { UploadedMediaInfo } from '@/api/blog'
import { getCurrentUserRole } from '@/utils/authUtils'
import { useInfiniteScroll } from '@/composables/useInfiniteScroll'
import request from '@/utils/request'

const loading = ref(false)
const posts = ref<BlogPost[]>([])
const currentPage = ref(1)       // 内部追踪，用于翻页请求
const perPage = ref(10)           // 首屏 10 条
const hasMore = ref(false)        // 是否还有更多数据
const total = ref(0)
const searchKeyword = ref('')
const filterAuthor = ref('')
const filterAuthorDisplay = ref('')
const hasCommittedSearch = ref(false)
const activeTab = ref<'published' | 'favorites' | 'draft' | 'deleted'>('published')

const searchPlaceholder = computed(() => {
  if (filterAuthor.value) return '搜索该作者的博文...'
  if (activeTab.value === 'favorites') return '搜索收藏...'
  if (activeTab.value === 'draft') return '搜索草稿...'
  return '搜索动态...'
})

const showCreateDialog = ref(false)
const editingPost = ref<BlogPost | null>(null)
const draftCount = ref(0)

const showLightbox = ref(false)
const lightboxMediaList = ref<BlogMedia[]>([])
const lightboxIndex = ref(0)

// 头像
const avatarUrl = ref('')
const avatarInputRef = ref<HTMLInputElement | null>(null)
import { getCurrentUserEmpId } from '@/utils/authUtils'
function getAvatarUrl(empId: string) { return `/api/posts/avatar/${empId}?t=${Date.now()}` }
function triggerAvatarUpload() { avatarInputRef.value?.click() }
async function onAvatarSelected(e: Event) {
  const inp = e.target as HTMLInputElement
  const file = inp.files?.[0]; if (!file) return
  const fd = new FormData(); fd.append('file', file)
  try {
    const res: any = await request.post('/api/posts/avatar/upload', fd, { headers: { 'Content-Type': 'multipart/form-data' } })
    if (res?.avatar_url) { avatarUrl.value = res.avatar_url + '?t=' + Date.now() }
    ElMessage.success('头像已更新')
  } catch (e: any) { ElMessage.error('上传失败') }
  finally { inp.value = '' }
}

const isAdmin = computed(() => getCurrentUserRole() === 'admin')

const tabs = computed(() => {
  const list: any[] = [{ key: 'published', label: '全部博文' }]
  if (draftCount.value > 0) list.push({ key: 'draft', label: '草稿' })
  list.push({ key: 'favorites', label: '收藏' })
  if (isAdmin.value) list.push({ key: 'deleted', label: '回收站' })
  return list
})

const emptyText = computed(() => {
  if (activeTab.value === 'deleted') return '回收站为空'
  if (activeTab.value === 'draft') return '暂无草稿'
  if (activeTab.value === 'favorites') return '暂无收藏'
  if (searchKeyword.value) return '未找到匹配的博文'
  return '暂无博文，快来发布第一条吧！'
})

// ===== 内联发布 =====
const publishContent = ref('')
const publishFiles = ref<{ type: string; url: string; file: File }[]>([])
const publishing = ref(false)
const uploadProgress = ref(0)
const publishDragOver = ref(false)
const publishEmojiVisible = ref(false)
const publishEmojiWrapperRef = ref<HTMLElement | null>(null)
const publishTextareaRef = ref<HTMLTextAreaElement | null>(null)

// 点击 emoji 面板外部时关闭
function onPublishEmojiOutsideClick(e: MouseEvent) {
  if (!publishEmojiVisible.value) return
  const target = e.target as HTMLElement
  if (publishEmojiWrapperRef.value?.contains(target)) return
  if (target.closest('.publish-emoji-btn')) return
  publishEmojiVisible.value = false
}
onMounted(() => document.addEventListener('mousedown', onPublishEmojiOutsideClick))
onUnmounted(() => document.removeEventListener('mousedown', onPublishEmojiOutsideClick))

function addPublishFiles(files: FileList | File[]) {
  for (let i = 0; i < files.length; i++) {
    const f = files[i]
    if (!f.type.startsWith('image/') && !f.type.startsWith('video/')) continue
    publishFiles.value.push({ type: f.type.startsWith('video/') ? 'video' : 'image', url: URL.createObjectURL(f), file: f })
  }
}
function onPublishMediaSelect(e: Event) { const inp = e.target as HTMLInputElement; if (inp.files) addPublishFiles(inp.files); inp.value = '' }
function onPublishPaste(e: ClipboardEvent) {
  const items = e.clipboardData?.items; if (!items) return
  const files: File[] = []
  for (let i = 0; i < items.length; i++) { const f = items[i].getAsFile(); if (f) files.push(f) }
  if (files.length > 0) { e.preventDefault(); addPublishFiles(files) }
}
function onPublishDrop(e: DragEvent) { publishDragOver.value = false; if (e.dataTransfer?.files) addPublishFiles(e.dataTransfer.files) }
function removePublishFile(i: number) { URL.revokeObjectURL(publishFiles.value[i].url); publishFiles.value.splice(i, 1) }

// ===== Emoji =====
function handlePublishEmoji(event: any) {
  const emoji: string = event.detail.emoji.unicode
  const textarea = publishTextareaRef.value
  if (textarea) {
    const start = textarea.selectionStart
    const end = textarea.selectionEnd
    publishContent.value =
      publishContent.value.substring(0, start) + emoji + publishContent.value.substring(end)
    nextTick(() => {
      const pos = start + emoji.length
      textarea.setSelectionRange(pos, pos)
      textarea.focus()
    })
  } else {
    publishContent.value += emoji
  }
  publishEmojiVisible.value = false
}

/**
 * 逐个上传快速发布表单中的所有文件（两阶段上传的阶段一）
 * 每文件独立超时（120s），不会因合并上传大文件导致超时误报
 */
async function uploadAllPublishFiles(): Promise<UploadedMediaInfo[]> {
  const results: UploadedMediaInfo[] = []
  const total = publishFiles.value.length

  for (let i = 0; i < publishFiles.value.length; i++) {
    const f = publishFiles.value[i]
    const result = await uploadSingleFile(f.file, (pct) => {
      // 总体进度 = (已完成文件 + 当前文件进度) / 总文件数
      uploadProgress.value = Math.round((i * 100 + pct) / total)
    })
    results.push(result)
  }
  uploadProgress.value = 100
  return results
}

async function handleSaveDraft() {
  if (!publishContent.value.trim() && publishFiles.value.length === 0) { ElMessage.warning('请输入草稿内容'); return }
  publishing.value = true; uploadProgress.value = 0
  try {
    // 阶段一：逐个上传文件
    const uploadedMedia = await uploadAllPublishFiles()
    // 阶段二：提交草稿元数据（瞬间完成）
    await saveDraftFromUploaded(publishContent.value, uploadedMedia)
    ElMessage.success('草稿已保存')
    publishContent.value = ''; publishFiles.value.forEach(f => URL.revokeObjectURL(f.url)); publishFiles.value = []
    await checkDraft()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '保存失败') }
  finally { publishing.value = false; uploadProgress.value = 0 }
}

async function handlePublish() {
  if (!publishContent.value.trim() && publishFiles.value.length === 0) { ElMessage.warning('请输入内容或添加媒体'); return }
  publishing.value = true; uploadProgress.value = 0
  try {
    // 阶段一：逐个上传文件
    const uploadedMedia = await uploadAllPublishFiles()
    // 阶段二：提交博文元数据（瞬间完成）
    await createPostFromUploaded(publishContent.value, uploadedMedia)
    ElMessage.success('发布成功')
    publishContent.value = ''
    publishFiles.value.forEach(f => URL.revokeObjectURL(f.url))
    publishFiles.value = []
    currentPage.value = 1; activeTab.value = 'published'; await loadPosts()
  } catch (e: any) { ElMessage.error(e?.response?.data?.message || e?.message || '发布失败') }
  finally { publishing.value = false; uploadProgress.value = 0 }
}

// ===== 数据加载 =====
onMounted(async () => {
  const empId = getCurrentUserEmpId()
  if (empId) avatarUrl.value = getAvatarUrl(empId)
  await loadPosts(); checkDraft()
})

function onSearchEnter() { searchKeyword.value = searchKeyword.value.trim(); hasCommittedSearch.value = true; currentPage.value = 1; loadPosts() }
function clearFilterAuthor() { filterAuthor.value = ''; searchKeyword.value = ''; hasCommittedSearch.value = false; currentPage.value = 1; loadPosts() }
function handleClearSearch() {
  if (filterAuthor.value || hasCommittedSearch.value) {
    searchKeyword.value = ''; filterAuthor.value = ''; hasCommittedSearch.value = false
    currentPage.value = 1; loadPosts()
  } else {
    searchKeyword.value = ''
  }
}

function onFilterAuthor(author: string, displayName: string) { filterAuthor.value = author; filterAuthorDisplay.value = displayName; activeTab.value = 'published'; currentPage.value = 1; searchKeyword.value = ''; loadPosts() }

function switchTab(key: string) { activeTab.value = key as any; currentPage.value = 1; searchKeyword.value = ''; filterAuthor.value = ''; loadPosts() }

async function checkDraft() {
  try { const res: any = await getDraft(); draftCount.value = Array.isArray(res) ? res.length : (res ? 1 : 0) }
  catch { /* ignore */ }
}

/**
 * 加载博文列表
 * @param reset - true=重置列表从第1页加载，false=追加下一页（无限滚动）
 */
async function loadPosts(reset = true) {
  if (reset) {
    currentPage.value = 1
    posts.value = []
    hasMore.value = false
  }
  loading.value = true
  try {
    let res: any
    if (activeTab.value === 'deleted') {
      res = await getDeletedPosts({ page: currentPage.value, per_page: perPage.value })
    } else if (activeTab.value === 'draft') {
      // 草稿：一次性全量加载，无分页
      const drafts: any = await getDraft()
      posts.value = Array.isArray(drafts) ? drafts : (drafts ? [drafts] : [])
      hasMore.value = false
      loading.value = false
      // 哨兵刷新（草稿加载后 DOM 变化）
      refreshSentinel()
      return
    } else if (activeTab.value === 'favorites') {
      res = await request.get('/api/posts/favorites', { params: { page: currentPage.value, per_page: perPage.value, search: searchKeyword.value || undefined } })
    } else {
      const params: any = { page: currentPage.value, per_page: perPage.value }
      if (searchKeyword.value) params.search = searchKeyword.value
      if (filterAuthor.value) params.author = filterAuthor.value
      res = await getPosts(params)
    }
    if (res) {
      const newPosts = res.posts || []
      if (reset) {
        posts.value = newPosts
      } else {
        // 追加模式：合并去重（防止网络重复请求导致重复数据）
        const existingIds = new Set(posts.value.map(p => p.id))
        posts.value.push(...newPosts.filter(p => !existingIds.has(p.id)))
      }
      total.value = res.total || 0
      hasMore.value = currentPage.value < (res.total_pages || 0)
    }
  } catch (e: any) { ElMessage.error('加载失败') }
  finally {
    loading.value = false
    // 数据更新后刷新哨兵观察（新元素可能把哨兵推出视口）
    nextTick(() => refreshSentinel())
  }
}

/** 无限滚动：加载下一页 */
async function loadMorePosts() {
  if (!hasMore.value || loading.value) return
  currentPage.value++
  await loadPosts(false)
}

// ========== 无限滚动哨兵 ==========
const { sentinelRef, isLoadingMore, refresh: refreshSentinel } = useInfiniteScroll(
  loadMorePosts,
  {
    threshold: 600,
    enabled: () => hasMore.value && !loading.value && activeTab.value !== 'draft',
  }
)

function openEditDialog(post: BlogPost) { editingPost.value = post; showCreateDialog.value = true }
async function onPostSaved() { showCreateDialog.value = false; editingPost.value = null; currentPage.value = 1; await loadPosts(); await checkDraft() }
async function onDraftSaved() { await checkDraft() }

async function handleDelete(post: BlogPost) {
  let action: string
  if (activeTab.value === 'deleted') { action = '彻底删除后将无法恢复，确定删除？' }
  else if (post.is_draft) { action = '确定彻底删除此草稿？' }
  else { action = '确定将此博文移至回收站？' }
  try {
    await ElMessageBox.confirm(action, '提示', { type: 'warning' })
    if (activeTab.value === 'deleted') { await permanentDeletePosts([post.id]); ElMessage.success('已彻底删除') }
    else if (post.is_draft) { await deleteDraft(post.id); ElMessage.success('草稿已删除') }
    else { await deletePost(post.id); ElMessage.success('已移至回收站') }
    await loadPosts(); if (post.is_draft) await checkDraft()
  } catch { /* cancelled */ }
}

async function handleToggleLike(post: BlogPost) {
  try { const res: any = await toggleLike(post.id); if (res) { post.is_liked = res.liked; post.like_count += res.liked ? 1 : -1 } }
  catch { /* ignore */ }
}

async function handleToggleFavorite(post: BlogPost) {
  try { const { toggleFavorite } = await import('@/api/blog'); const res: any = await toggleFavorite(post.id); if (res) { post.is_favorited = res.favorited; post.favorite_count += res.favorited ? 1 : -1 } }
  catch { /* ignore */ }
}

function handleMediaClick(media: any, index: number, mediaList?: any[]) {
  if (mediaList) { lightboxMediaList.value = mediaList; lightboxIndex.value = index; showLightbox.value = true; return }
  for (const post of posts.value) {
    const idx = post.media.findIndex(m => m.id === media.id)
    if (idx >= 0) {
      lightboxMediaList.value = post.media.filter((m: any) => m.media_type === 'image' || (m.media_type === 'video' && m.compress_status !== 'pending'))
      lightboxIndex.value = lightboxMediaList.value.findIndex(m => m.id === media.id); showLightbox.value = true; return
    }
  }
}
</script>

<style scoped>
.blog-page { min-height: 100vh; background: #f3f4f6; }
.blog-container { max-width: 672px; margin: 0 auto; padding: 16px; }
@media (max-width: 768px) { .blog-container { padding: 12px 8px; } }

/* 发布框 */
.publish-box { background: #fff; border-radius: 12px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); padding: 16px; margin-bottom: 16px; transition: background 0.2s, box-shadow 0.2s; }
.publish-box.drag-over { background: rgba(59,130,246,0.04); box-shadow: 0 0 0 2px #3b82f6; }
.publish-textarea { width: 100%; border: 1px solid rgba(0,0,0,0.08); border-radius: 8px; resize: none; outline: none; font-size: 15px; color: #1f2937; padding: 10px; background: #fafafa; box-sizing: border-box; }
.publish-textarea:focus { border-color: #3b82f6; background: #fff; }
.publish-upload-btn { display: inline-flex; align-items: center; gap: 4px; padding: 8px 10px; color: #9ca3af; cursor: pointer; border-radius: 8px; transition: all 0.15s; }
.publish-upload-btn:hover { color: #3b82f6; background: #f3f4f6; }
.publish-emoji-btn { display: inline-flex; align-items: center; justify-content: center; padding: 6px 10px; background: none; border: none; cursor: pointer; border-radius: 8px; font-size: 18px; line-height: 1; transition: all 0.15s; }
.publish-emoji-btn:hover { background: #f3f4f6; }
.emoji-wrapper { position: relative; }
.emoji-picker { position: absolute; bottom: 100%; left: 0; z-index: 200; margin-bottom: 4px; height: 260px; border-radius: 12px; --num-columns: 8; --border-radius: 12px; box-shadow: 0 4px 20px rgba(0,0,0,0.15); }
.publish-draft-btn { background: #fff; color: #6b7280; border: 1px solid #d1d5db; padding: 8px 16px; border-radius: 8px; font-size: 14px; cursor: pointer; transition: all 0.15s; }
.publish-draft-btn:hover { background: #f3f4f6; color: #374151; }
.publish-submit-btn { background: #3b82f6; color: #fff; border: none; padding: 8px 24px; border-radius: 8px; font-size: 14px; font-weight: 500; cursor: pointer; transition: background 0.15s; }
.publish-submit-btn:hover { background: #2563eb; }
.publish-submit-btn:disabled, .publish-draft-btn:disabled { opacity: 0.6; cursor: default; }
.upload-progress-wrap { display: flex; align-items: center; gap: 10px; }
.upload-progress-bar { flex: 1; height: 6px; background: #e5e7eb; border-radius: 3px; overflow: hidden; }
.upload-progress-fill { height: 100%; background: #409eff; border-radius: 3px; transition: width 0.3s ease; }
.upload-progress-text { font-size: 12px; color: #606266; white-space: nowrap; }
.publish-preview-item { position: relative; width: 72px; height: 72px; border-radius: 8px; overflow: hidden; border: 1px solid rgba(0,0,0,0.06); }
.publish-preview-remove { position: absolute; top: 2px; right: 2px; width: 18px; height: 18px; background: #ef4444; color: #fff; border: none; border-radius: 50%; font-size: 12px; line-height: 1; cursor: pointer; display: flex; align-items: center; justify-content: center; }

/* 搜索框 */
.search-box { position: relative; margin-bottom: 12px; display: flex; align-items: center; }
.search-icon { position: absolute; left: 12px; z-index: 1; pointer-events: none; }
.search-input { width: 100%; padding: 10px 16px 10px 36px; border: 1px solid #e5e7eb; border-radius: 12px; font-size: 14px; outline: none; background: #fff; transition: border-color 0.15s; box-sizing: border-box; }
.search-input:focus { border-color: #3b82f6; box-shadow: 0 0 0 2px rgba(59,130,246,0.1); }
.filter-tag { display: inline-flex; align-items: center; gap: 4px; margin-left: 8px; padding: 2px 8px; background: #eff6ff; color: #3b82f6; border-radius: 6px; font-size: 12px; white-space: nowrap; flex-shrink: 0; }
.filter-tag-close { background: none; border: none; color: inherit; cursor: pointer; padding: 0; font-size: 14px; line-height: 1; }
.search-clear-btn {
  flex-shrink: 0; padding: 4px 10px; margin-left: 6px;
  background: #f3f4f6; color: #6b7280; border: none; border-radius: 6px;
  font-size: 12px; cursor: pointer; transition: all 0.15s; white-space: nowrap;
}
.search-clear-btn:hover { background: #e5e7eb; color: #374151; }

/* 工具栏 */
.blog-tabs { display: flex; gap: 4px; margin-bottom: 16px; background: #fff; border-radius: 10px; padding: 4px; box-shadow: 0 1px 2px rgba(0,0,0,0.05); }
.blog-tab { flex: 1; padding: 8px 0; border: none; background: transparent; border-radius: 8px; font-size: 13px; color: #6b7280; cursor: pointer; transition: all 0.15s; position: relative; display: flex; align-items: center; justify-content: center; gap: 4px; }
.blog-tab:hover { color: #374151; background: #f3f4f6; }
.blog-tab.active { color: #3b82f6; background: #eff6ff; font-weight: 500; }
.tab-badge { font-size: 11px; background: #3b82f6; color: #fff; border-radius: 10px; padding: 1px 6px; min-width: 16px; text-align: center; }

.blog-feed { min-height: 300px; }

/* 无限滚动哨兵 */
.scroll-sentinel {
  display: flex;
  justify-content: center;
  align-items: center;
  height: 40px;
  margin: 12px 0;
}
.scroll-loading {
  font-size: 13px;
  color: #9ca3af;
}
</style>
