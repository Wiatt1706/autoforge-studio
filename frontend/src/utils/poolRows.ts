import { t } from '../locale'
import type { DataPool, DataPoolItem, PoolReviewDecision } from '../types'

export const poolStates = {
  available: t('可用', 'Available'),
  consumed: t('已使用', 'Consumed'),
  claimed: t('处理中', 'In progress'),
  review: t('待核对', 'Review'),
}

export function isPoolRowLocked(item: Pick<DataPoolItem, 'status'>) {
  return item.status === 'claimed' || item.status === 'review'
}

export function hasLockedPoolRows(pool: Pick<DataPool, 'claimed_count' | 'review_count'>) {
  return !!(pool.claimed_count || pool.review_count)
}

export const reviewActions = {
  complete: {
    label: t('确认已完成', 'Confirm completion'),
    warning: t('确认实际操作已完成？这条记录将标为已使用，后续流程会跳过它。',
      'Did the operation finish? This row will be marked as consumed and skipped on future runs.'),
    success: t('记录已标为已使用', 'Row marked as consumed'),
  },
  release: {
    label: t('重新开放', 'Reopen'),
    warning: t('重新开放后，流程可再次取用这条记录。请确认重复执行不会产生额外影响。',
      'This row will be available to workflows again. Confirm that repeating the operation is safe.'),
    success: t('记录已重新开放', 'Row reopened'),
  },
} satisfies Record<PoolReviewDecision, { label: string; warning: string; success: string }>
