/**
 * React Query hooks for HelixAI API
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '@/api'
import type { WorkflowCreateRequest } from '@/types'

// Query keys
export const queryKeys = {
  health: ['health'],
  workflows: ['workflows'],
  workflow: (id: string) => ['workflow', id],
  tasks: (workflowId?: string) => ['tasks', workflowId],
  task: (id: string) => ['task', id],
  workers: ['workers'],
  worker: (id: string) => ['worker', id],
  queueStats: ['queueStats'],
  metrics: ['metrics'],
}

// ==================== Health ====================

export function useHealth() {
  return useQuery({
    queryKey: queryKeys.health,
    queryFn: () => api.checkHealth(),
    refetchInterval: 10000,
    retry: 1,
  })
}

// ==================== Workflows ====================

export function useWorkflows() {
  return useQuery({
    queryKey: queryKeys.workflows,
    queryFn: () => api.getWorkflows(),
    refetchInterval: 5000,
  })
}

export function useWorkflow(id: string) {
  return useQuery({
    queryKey: queryKeys.workflow(id),
    queryFn: () => api.getWorkflow(id),
    enabled: !!id,
    refetchInterval: 2000,
  })
}

export function useCreateWorkflow() {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: (data: WorkflowCreateRequest) => api.createWorkflow(data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.workflows })
    },
  })
}

export function useStartWorkflow() {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: (id: string) => api.startWorkflow(id),
    onSuccess: (_, id) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.workflow(id) })
      queryClient.invalidateQueries({ queryKey: queryKeys.workflows })
    },
  })
}

export function useDeleteWorkflow() {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: (id: string) => api.deleteWorkflow(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.workflows })
    },
  })
}

// ==================== Tasks ====================

export function useTasks(workflowId?: string) {
  return useQuery({
    queryKey: queryKeys.tasks(workflowId),
    queryFn: () => api.getTasks(workflowId),
    refetchInterval: 2000,
  })
}

export function useTask(id: string) {
  return useQuery({
    queryKey: queryKeys.task(id),
    queryFn: () => api.getTask(id),
    enabled: !!id,
    refetchInterval: 1000,
  })
}

export function useRetryTask() {
  const queryClient = useQueryClient()
  
  return useMutation({
    mutationFn: (id: string) => api.retryTask(id),
    onSuccess: (task) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.task(task.id) })
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks(task.workflow_id) })
    },
  })
}

// ==================== Workers ====================

export function useWorkers() {
  return useQuery({
    queryKey: queryKeys.workers,
    queryFn: () => api.getWorkers(),
    refetchInterval: 5000,
  })
}

export function useWorker(id: string) {
  return useQuery({
    queryKey: queryKeys.worker(id),
    queryFn: () => api.getWorker(id),
    enabled: !!id,
    refetchInterval: 3000,
  })
}

// ==================== Queue ====================

export function useQueueStats() {
  return useQuery({
    queryKey: queryKeys.queueStats,
    queryFn: () => api.getQueueStats(),
    refetchInterval: 3000,
  })
}

// ==================== Metrics ====================

export function useMetrics() {
  return useQuery({
    queryKey: queryKeys.metrics,
    queryFn: () => api.getMetrics(),
    refetchInterval: 10000,
  })
}
