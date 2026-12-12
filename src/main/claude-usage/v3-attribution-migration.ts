import type {
  ClaudeUsageDailyAggregate,
  ClaudeUsagePersistedFile,
  ClaudeUsageSession
} from './types'
import type { ClaudeUsageWorktreeLookup } from './worktree-attribution'
import {
  finalizeClaudeSessions,
  mergeClaudeDailyAggregates,
  mergeClaudeLocations
} from './usage-aggregation'
import { buildClaudeUsageProjectionIntegrity } from './transcript-projection-integrity'
import { restoreEncounterOrder } from './transcript-token-checkpoint'

/** V3 retained the literal cwd of unowned groups. Owned groups may have stronger evidence than an offline alias supplies today. */
export async function migrateClaudeUsageV3Attribution(
  file: ClaudeUsagePersistedFile,
  lookup: ClaudeUsageWorktreeLookup
): Promise<ClaudeUsagePersistedFile> {
  const recovered = new Map<string, { projectLabel: string; repoId: string; worktreeId: string }>()
  const keys = new Set(file.dailyAggregates.map((row) => row.projectKey))
  for (const key of keys) {
    if (key.startsWith('cwd:')) {
      const owner = await lookup(key.slice(4))
      if (owner) {
        recovered.set(key, {
          projectLabel: owner.displayName,
          repoId: owner.repoId,
          worktreeId: owner.worktreeId
        })
      }
    }
  }
  const migrated = { ...file, projectionVersion: 4 }
  if (!recovered.size) {
    return migrated
  }
  const projectKey = (key: string) => {
    const owner = recovered.get(key)
    return owner ? `worktree:${owner.worktreeId}` : key
  }
  const sessions = new Map<string, ClaudeUsageSession>()
  for (const session of file.sessions) {
    const locations = session.locationBreakdown.map((location) => ({
      ...location,
      ...recovered.get(location.locationKey),
      locationKey: projectKey(location.locationKey)
    }))
    const next = { ...session, locationBreakdown: [] }
    mergeClaudeLocations(next.locationBreakdown, locations)
    sessions.set(session.sessionId, next)
  }
  const daily = new Map<string, ClaudeUsageDailyAggregate>()
  mergeClaudeDailyAggregates(
    daily,
    file.dailyAggregates.map((row) => ({
      ...row,
      ...recovered.get(row.projectKey),
      projectKey: projectKey(row.projectKey)
    }))
  )
  migrated.dailyAggregates = [...daily.values()]
  const checkpoint = file.parseResumeState
  if (checkpoint) {
    const order = new Map(
      checkpoint.encounterOrder.map(({ sessionId, projectKeys }) => [
        sessionId,
        [...new Set(projectKeys.map(projectKey))]
      ])
    )
    migrated.sessions = finalizeClaudeSessions(restoreEncounterOrder(sessions, order))
    migrated.parseResumeState = {
      ...checkpoint,
      encounterOrder: [...order].map(([sessionId, projectKeys]) => ({ sessionId, projectKeys })),
      projections: checkpoint.projections.map((row) => ({
        ...row,
        projectKey: projectKey(row.projectKey)
      }))
    }
    migrated.parseResumeState.projectionIntegrity = buildClaudeUsageProjectionIntegrity(migrated)
  } else {
    migrated.sessions = finalizeClaudeSessions(sessions)
  }
  return migrated
}
