<template>
  <div class="notice-root">
  <el-popover placement="bottom" :width="344" trigger="click" popper-class="notice-popover" @show="notice.load()">
    <template #reference>
      <el-badge :value="notice.unreadCount" :hidden="!notice.unreadCount" :max="99" class="notice-badge">
        <button class="notice-trigger hover-effect" type="button" aria-label="通知公告">
          <PvGlyph name="bell" />
        </button>
      </el-badge>
    </template>

    <div class="notice-panel">
      <div class="notice-head">
        <b>通知公告</b>
        <span v-if="notice.unreadCount" class="notice-unread">{{ notice.unreadCount }} 条未读</span>
        <el-button link type="primary" size="small" :disabled="!notice.unreadCount" @click="notice.markAllRead()">全部已读</el-button>
      </div>
      <el-scrollbar max-height="330px">
        <div v-if="notice.items.length" class="notice-list">
          <div v-for="item in notice.items" :key="item.id" class="notice-item" :class="{ 'is-unread': notice.isUnread(item) }" @click="open(item)">
            <span class="notice-type" :class="item.type === '公告' ? 'is-announce' : 'is-notify'">{{ item.type }}</span>
            <div class="notice-body">
              <div class="notice-title">{{ item.title }}</div>
              <div class="notice-time">{{ item.updatedAt || item.createdAt }}<template v-if="item.createdBy"> · {{ item.createdBy }}</template></div>
            </div>
          </div>
        </div>
        <el-empty v-else :image-size="60" description="暂无通知" />
      </el-scrollbar>
      <div class="notice-foot">
        <el-button link type="primary" size="small" @click="goMore">查看全部</el-button>
      </div>
    </div>
  </el-popover>

  <el-dialog v-model="visible" :title="current?.title" width="min(560px,94vw)" append-to-body>
    <div v-if="current" class="notice-detail">
      <div class="notice-detail-meta">
        <el-tag :type="current.type === '公告' ? 'success' : 'warning'" size="small" effect="light">{{ current.type }}</el-tag>
        <span>{{ current.updatedAt || current.createdAt }}</span>
        <span v-if="current.createdBy">发布人：{{ current.createdBy }}</span>
      </div>
      <div class="notice-detail-content">{{ current.content }}</div>
    </div>
  </el-dialog>
  </div>
</template>

<script setup>
import useNoticeStore from '@/store/modules/notice'
import useUserStore from '@/store/modules/user'

const router = useRouter()
const notice = useNoticeStore()
const userStore = useUserStore()
const visible = ref(false)
const current = ref(null)

onMounted(() => {
  notice.load()
  const timer = setInterval(() => notice.load(), 60000)
  onBeforeUnmount(() => clearInterval(timer))
})

function open(item) {
  current.value = item
  visible.value = true
  notice.markRead([item.id])
}

function goMore() {
  router.push(userStore.can('system:manage') ? '/platform/notice' : '/index')
}
</script>

<style lang="scss" scoped>
.notice-root {
  display: inline-flex;
  align-items: center;
  height: 56px;
}

.notice-badge {
  display: inline-flex;
  align-items: center;
}

.notice-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 56px;
  padding: 0 8px;
  font-size: 17px;
  color: var(--text-regular);
  cursor: pointer;
  outline: none;
  transition: background-color var(--transition-fast) var(--ease-in-out), color var(--transition-fast) var(--ease-in-out);

  &:hover {
    background: var(--bg-hover);
    color: var(--text-primary);
  }

  &:focus-visible {
    outline: 2px solid var(--color-primary);
    outline-offset: -2px;
    border-radius: var(--radius-md);
  }
}

.notice-panel {
  .notice-head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding-bottom: var(--space-2);
    margin-bottom: var(--space-1);
    border-bottom: 1px solid var(--border-lighter);

    b {
      font-size: var(--text-md);
      color: var(--text-primary);
    }

    .notice-unread {
      font-size: var(--text-xs);
      color: var(--text-secondary);
    }

    .el-button {
      margin-left: auto;
    }
  }

  .notice-item {
    display: flex;
    gap: var(--space-2);
    padding: 9px 8px;
    border-radius: var(--radius-md);
    cursor: pointer;
    transition: background-color var(--transition-fast) var(--ease-in-out);

    &:hover {
      background: var(--bg-hover);
    }

    &.is-unread .notice-title {
      font-weight: var(--weight-semibold);
      color: var(--text-primary);
    }

    .notice-type {
      flex-shrink: 0;
      margin-top: 1px;
      padding: 0 6px;
      height: 20px;
      line-height: 20px;
      border-radius: var(--radius-sm);
      font-size: var(--text-xs);

      &.is-notify {
        background: #fff8e6;
        color: #b7791f;
      }

      &.is-announce {
        background: #e8f5e9;
        color: #276749;
      }
    }

    .notice-body {
      min-width: 0;
    }

    .notice-title {
      font-size: var(--text-sm);
      color: var(--text-regular);
      line-height: 1.5;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .notice-time {
      margin-top: 2px;
      font-size: var(--text-xs);
      color: var(--text-secondary);
    }
  }

  .notice-foot {
    display: flex;
    justify-content: center;
    padding-top: var(--space-1);
    border-top: 1px solid var(--border-lighter);
  }
}

.notice-detail-meta {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-size: var(--text-sm);
  color: var(--text-secondary);
  margin-bottom: var(--space-4);
}

.notice-detail-content {
  white-space: pre-wrap;
  line-height: 1.8;
  color: var(--text-regular);
}
</style>

<style lang="scss">
html.dark .notice-popover .notice-item .notice-type.is-notify {
  background: rgba(245, 158, 11, 0.16);
  color: #fbbf24;
}

html.dark .notice-popover .notice-item .notice-type.is-announce {
  background: rgba(22, 163, 74, 0.18);
  color: #4ade80;
}
</style>
