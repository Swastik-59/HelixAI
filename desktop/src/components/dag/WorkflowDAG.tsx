/**
 * DAG Visualization Component
 * 
 * Renders workflow tasks as a directed acyclic graph using React Flow.
 */

import { useCallback, useEffect, useMemo } from 'react'
import ReactFlow, {
  Node,
  Edge,
  Controls,
  MiniMap,
  Background,
  useNodesState,
  useEdgesState,
  BackgroundVariant,
  Panel,
} from 'reactflow'
import dagre from 'dagre'
import 'reactflow/dist/style.css'

import { TaskNode } from './TaskNode'
import type { Task } from '@/types'

interface WorkflowDAGProps {
  tasks: Task[]
  selectedTaskId: string | null
  onSelectTask: (taskId: string | null) => void
  className?: string
  highlightStatuses?: string[]
}

// Custom node types
const nodeTypes = {
  taskNode: TaskNode,
}

// Layout configuration
const dagreGraph = new dagre.graphlib.Graph()
dagreGraph.setDefaultEdgeLabel(() => ({}))

const NODE_WIDTH = 200
const NODE_HEIGHT = 92

/**
 * Calculate node positions using dagre layout algorithm
 */
function getLayoutedElements(
  tasks: Task[],
  selectedTaskId: string | null,
  highlightStatuses?: string[]
): { nodes: Node[]; edges: Edge[] } {
  dagreGraph.setGraph({ rankdir: 'TB', nodesep: 50, ranksep: 80 })

  // Add nodes
  tasks.forEach((task) => {
    dagreGraph.setNode(task.id, { width: NODE_WIDTH, height: NODE_HEIGHT })
  })

  // Add edges based on parent_ids
  const edges: Edge[] = []
  tasks.forEach((task) => {
    if (task.parent_ids && task.parent_ids.length > 0) {
      task.parent_ids.forEach((parentId) => {
        dagreGraph.setEdge(parentId, task.id)
        edges.push({
          id: `${parentId}-${task.id}`,
          source: parentId,
          target: task.id,
          animated: task.status === 'RUNNING',
          style: {
            stroke: getEdgeColor(task.status),
            strokeWidth: 2,
          },
        })
      })
    }
  })

  dagre.layout(dagreGraph)

  // Create nodes with calculated positions
  const highlightSet = new Set(highlightStatuses || [])

  const nodes: Node[] = tasks.map((task) => {
    const nodeWithPosition = dagreGraph.node(task.id)
    const isHighlighted = highlightSet.size === 0 || highlightSet.has(task.status)
    return {
      id: task.id,
      type: 'taskNode',
      position: {
        x: nodeWithPosition.x - NODE_WIDTH / 2,
        y: nodeWithPosition.y - NODE_HEIGHT / 2,
      },
      data: {
        task,
        isSelected: task.id === selectedTaskId,
        isDimmed: !isHighlighted,
      },
    }
  })

  return { nodes, edges }
}

function getEdgeColor(status: Task['status']): string {
  switch (status) {
    case 'COMPLETED':
      return '#10b981' // green
    case 'RUNNING':
      return '#3b82f6' // blue
    case 'FAILED':
      return '#ef4444' // red
    case 'QUEUED':
      return '#f59e0b' // yellow
    default:
      return '#6b7280' // gray
  }
}

export function WorkflowDAG({
  tasks,
  selectedTaskId,
  onSelectTask,
  className = '',
  highlightStatuses = [],
}: WorkflowDAGProps) {
  const { nodes: layoutedNodes, edges: layoutedEdges } = useMemo(
    () => getLayoutedElements(tasks, selectedTaskId, highlightStatuses),
    [tasks, selectedTaskId, highlightStatuses]
  )

  const [nodes, setNodes, onNodesChange] = useNodesState(layoutedNodes)
  const [edges, setEdges, onEdgesChange] = useEdgesState(layoutedEdges)

  // Update nodes when tasks change
  useEffect(() => {
    const { nodes: newNodes, edges: newEdges } = getLayoutedElements(
      tasks,
      selectedTaskId,
      highlightStatuses
    )
    setNodes(newNodes)
    setEdges(newEdges)
  }, [tasks, selectedTaskId, highlightStatuses, setNodes, setEdges])

  // Handle node click
  const onNodeClick = useCallback(
    (_: React.MouseEvent, node: Node) => {
      onSelectTask(node.id)
    },
    [onSelectTask]
  )

  // Handle pane click (deselect)
  const onPaneClick = useCallback(() => {
    onSelectTask(null)
  }, [onSelectTask])

  // Calculate stats
  const stats = useMemo(() => {
    const completed = tasks.filter((t) => t.status === 'COMPLETED').length
    const running = tasks.filter((t) => t.status === 'RUNNING').length
    const failed = tasks.filter((t) => t.status === 'FAILED').length
    const pending = tasks.filter(
      (t) => t.status === 'PENDING' || t.status === 'QUEUED'
    ).length
    return { completed, running, failed, pending, total: tasks.length }
  }, [tasks])

  if (tasks.length === 0) {
    return (
      <div className={`flex items-center justify-center h-full ${className}`}>
        <p className="text-gray-500 dark:text-gray-400">
          No tasks in this workflow
        </p>
      </div>
    )
  }

  return (
    <div className={`h-full w-full ${className}`}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onNodeClick={onNodeClick}
        onPaneClick={onPaneClick}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.2 }}
        minZoom={0.1}
        maxZoom={2}
      >
        <Controls className="bg-slate-900/80 border border-slate-800 text-slate-200" />
        <MiniMap
          nodeColor={(node) => {
            const status = node.data?.task?.status
            switch (status) {
              case 'COMPLETED':
                return '#10b981'
              case 'RUNNING':
                return '#3b82f6'
              case 'FAILED':
                return '#ef4444'
              case 'QUEUED':
                return '#f59e0b'
              default:
                return '#6b7280'
            }
          }}
          maskColor="rgba(7, 11, 22, 0.6)"
          className="!bg-slate-900/70 !border !border-slate-800 !shadow-lg"
        />
        <Background variant={BackgroundVariant.Dots} gap={14} size={1} color="#1f2937" />

        {/* Stats Panel */}
        <Panel position="top-left" className="bg-slate-900/80 border border-slate-800 p-3 rounded-lg shadow-xl shadow-black/40 text-slate-100 text-sm">
          <div className="flex gap-4">
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-emerald-400" />
              <span>{stats.completed} completed</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-blue-400 animate-pulse" />
              <span>{stats.running} running</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-red-400" />
              <span>{stats.failed} failed</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-amber-400" />
              <span>{stats.pending} pending</span>
            </div>
          </div>
        </Panel>

        {/* Legend */}
        <Panel position="bottom-right" className="bg-slate-900/85 border border-slate-800 p-3 rounded-lg shadow-lg shadow-black/30 text-xs text-slate-200 space-y-1">
          <div className="flex items-center gap-2"><span className="w-3 h-3 rounded-full bg-emerald-400" />Completed</div>
          <div className="flex items-center gap-2"><span className="w-3 h-3 rounded-full bg-blue-400" />Running</div>
          <div className="flex items-center gap-2"><span className="w-3 h-3 rounded-full bg-amber-400" />Queued/Pending</div>
          <div className="flex items-center gap-2"><span className="w-3 h-3 rounded-full bg-red-400" />Failed</div>
        </Panel>
      </ReactFlow>
    </div>
  )
}

export default WorkflowDAG
