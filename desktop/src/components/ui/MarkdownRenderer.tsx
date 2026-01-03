/**
 * Markdown Renderer Component
 * 
 * Renders markdown content with syntax highlighting for code blocks.
 * Supports GitHub Flavored Markdown features.
 */

import { useMemo, useState } from 'react'

interface MarkdownRendererProps {
  content: string
  className?: string
}

// Simple code block with copy functionality
function CodeBlock({ language, code }: { language: string, code: string }) {
  const [copied, setCopied] = useState(false)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy:', err)
    }
  }

  return (
    <div className="relative group my-3 rounded-xl overflow-hidden bg-[#1a1a2e] border border-[#2a2a3e]">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 bg-[#252535] border-b border-[#2a2a3e]">
        <span className="text-xs font-mono text-slate-400">{language || 'code'}</span>
        <button
          onClick={handleCopy}
          className="flex items-center gap-1.5 px-2 py-1 text-xs rounded-md bg-[#2a2a3e] hover:bg-[#3a3a4e] text-slate-400 hover:text-slate-200 transition-colors"
        >
          {copied ? (
            <>
              <svg className="w-3.5 h-3.5 text-emerald-400" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
              </svg>
              Copied!
            </>
          ) : (
            <>
              <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 16H6a2 2 0 01-2-2V6a2 2 0 012-2h8a2 2 0 012 2v2m-6 12h8a2 2 0 002-2v-8a2 2 0 00-2-2h-8a2 2 0 00-2 2v8a2 2 0 002 2z" />
              </svg>
              Copy
            </>
          )}
        </button>
      </div>
      {/* Code content */}
      <pre className="p-4 overflow-x-auto text-sm font-mono leading-relaxed text-slate-300">
        <code>{highlightSyntax(code, language)}</code>
      </pre>
    </div>
  )
}

// Basic syntax highlighting (no external dependencies)
function highlightSyntax(code: string, language: string): JSX.Element {
  const lines = code.split('\n')
  
  // Keywords for common languages
  const keywords: Record<string, string[]> = {
    python: ['def', 'class', 'import', 'from', 'return', 'if', 'elif', 'else', 'for', 'while', 'try', 'except', 'finally', 'with', 'as', 'async', 'await', 'yield', 'lambda', 'True', 'False', 'None', 'and', 'or', 'not', 'in', 'is', 'pass', 'break', 'continue', 'raise', 'assert'],
    javascript: ['function', 'const', 'let', 'var', 'return', 'if', 'else', 'for', 'while', 'try', 'catch', 'finally', 'throw', 'new', 'class', 'extends', 'import', 'export', 'default', 'from', 'async', 'await', 'true', 'false', 'null', 'undefined', 'this', 'super', 'typeof', 'instanceof'],
    typescript: ['function', 'const', 'let', 'var', 'return', 'if', 'else', 'for', 'while', 'try', 'catch', 'finally', 'throw', 'new', 'class', 'extends', 'import', 'export', 'default', 'from', 'async', 'await', 'true', 'false', 'null', 'undefined', 'this', 'super', 'typeof', 'instanceof', 'interface', 'type', 'enum', 'implements', 'private', 'public', 'protected', 'readonly'],
    bash: ['if', 'then', 'else', 'fi', 'for', 'while', 'do', 'done', 'case', 'esac', 'function', 'return', 'exit', 'echo', 'export', 'source', 'cd', 'ls', 'cat', 'grep', 'find', 'sed', 'awk', 'sudo', 'apt', 'pip', 'npm', 'git'],
    shell: ['if', 'then', 'else', 'fi', 'for', 'while', 'do', 'done', 'case', 'esac', 'function', 'return', 'exit', 'echo', 'export', 'source', 'cd', 'ls', 'cat', 'grep', 'find', 'sed', 'awk', 'sudo', 'apt', 'pip', 'npm', 'git'],
    json: [],
    sql: ['SELECT', 'FROM', 'WHERE', 'INSERT', 'UPDATE', 'DELETE', 'CREATE', 'DROP', 'TABLE', 'INDEX', 'JOIN', 'LEFT', 'RIGHT', 'INNER', 'OUTER', 'ON', 'AND', 'OR', 'NOT', 'NULL', 'AS', 'ORDER', 'BY', 'GROUP', 'HAVING', 'LIMIT', 'OFFSET'],
  }

  const lang = language.toLowerCase()
  const langKeywords = keywords[lang] || []

  return (
    <>
      {lines.map((line, i) => (
        <div key={i} className="table-row">
          <span className="table-cell pr-4 text-slate-600 select-none text-right w-8">
            {i + 1}
          </span>
          <span className="table-cell">
            {highlightLine(line, langKeywords, lang)}
          </span>
        </div>
      ))}
    </>
  )
}

function highlightLine(line: string, keywords: string[], lang: string): JSX.Element {
  // Simple tokenization - this is a basic version
  const tokens: JSX.Element[] = []
  let remaining = line
  let key = 0

  while (remaining.length > 0) {
    // Check for comments
    const commentMatch = remaining.match(/^(#.*|\/\/.*)/)
    if (commentMatch) {
      tokens.push(<span key={key++} className="text-slate-500 italic">{commentMatch[0]}</span>)
      remaining = remaining.slice(commentMatch[0].length)
      continue
    }

    // Check for strings
    const stringMatch = remaining.match(/^(["'`])((?:\\.|(?!\1).)*)\1/)
    if (stringMatch) {
      tokens.push(<span key={key++} className="text-emerald-400">{stringMatch[0]}</span>)
      remaining = remaining.slice(stringMatch[0].length)
      continue
    }

    // Check for numbers
    const numberMatch = remaining.match(/^\b(\d+\.?\d*)\b/)
    if (numberMatch) {
      tokens.push(<span key={key++} className="text-amber-400">{numberMatch[0]}</span>)
      remaining = remaining.slice(numberMatch[0].length)
      continue
    }

    // Check for keywords
    const wordMatch = remaining.match(/^([a-zA-Z_]\w*)/)
    if (wordMatch) {
      const word = wordMatch[0]
      if (keywords.includes(word)) {
        tokens.push(<span key={key++} className="text-purple-400 font-semibold">{word}</span>)
      } else if (lang === 'python' && word.startsWith('__') && word.endsWith('__')) {
        tokens.push(<span key={key++} className="text-amber-300">{word}</span>)
      } else if (remaining.slice(word.length).trimStart().startsWith('(')) {
        tokens.push(<span key={key++} className="text-blue-400">{word}</span>)
      } else {
        tokens.push(<span key={key++}>{word}</span>)
      }
      remaining = remaining.slice(word.length)
      continue
    }

    // Operators and punctuation
    const opMatch = remaining.match(/^([+\-*/%=<>!&|^~]+|[{}[\]();,.:])/)
    if (opMatch) {
      tokens.push(<span key={key++} className="text-slate-400">{opMatch[0]}</span>)
      remaining = remaining.slice(opMatch[0].length)
      continue
    }

    // Whitespace
    const wsMatch = remaining.match(/^(\s+)/)
    if (wsMatch) {
      tokens.push(<span key={key++}>{wsMatch[0]}</span>)
      remaining = remaining.slice(wsMatch[0].length)
      continue
    }

    // Default: single character
    tokens.push(<span key={key++}>{remaining[0]}</span>)
    remaining = remaining.slice(1)
  }

  return <>{tokens}</>
}

// Main Markdown Renderer
export function MarkdownRenderer({ content, className = '' }: MarkdownRendererProps) {
  const rendered = useMemo(() => {
    if (!content) return null
    
    const elements: JSX.Element[] = []
    let key = 0
    
    // Split by code blocks first
    const codeBlockRegex = /```(\w*)\n([\s\S]*?)```/g
    let lastIndex = 0
    let match: RegExpExecArray | null
    
    while ((match = codeBlockRegex.exec(content)) !== null) {
      // Add text before code block
      if (match.index > lastIndex) {
        const textBefore = content.slice(lastIndex, match.index)
        elements.push(<span key={key++}>{renderInlineMarkdown(textBefore)}</span>)
      }
      
      // Add code block
      elements.push(
        <CodeBlock key={key++} language={match[1] || 'text'} code={match[2].trim()} />
      )
      
      lastIndex = match.index + match[0].length
    }
    
    // Add remaining text
    if (lastIndex < content.length) {
      elements.push(<span key={key++}>{renderInlineMarkdown(content.slice(lastIndex))}</span>)
    }
    
    return elements
  }, [content])

  return <div className={`markdown-content ${className}`}>{rendered}</div>
}

// Render inline markdown (bold, italic, code, links)
function renderInlineMarkdown(text: string): JSX.Element[] {
  const elements: JSX.Element[] = []
  let remaining = text
  let key = 0

  while (remaining.length > 0) {
    // Inline code
    const inlineCodeMatch = remaining.match(/^`([^`]+)`/)
    if (inlineCodeMatch) {
      elements.push(
        <code key={key++} className="px-1.5 py-0.5 rounded bg-[#2a2a3e] text-pink-400 font-mono text-sm">
          {inlineCodeMatch[1]}
        </code>
      )
      remaining = remaining.slice(inlineCodeMatch[0].length)
      continue
    }

    // Bold
    const boldMatch = remaining.match(/^\*\*(.+?)\*\*/)
    if (boldMatch) {
      elements.push(<strong key={key++} className="font-semibold text-slate-100">{boldMatch[1]}</strong>)
      remaining = remaining.slice(boldMatch[0].length)
      continue
    }

    // Italic
    const italicMatch = remaining.match(/^\*(.+?)\*/)
    if (italicMatch) {
      elements.push(<em key={key++} className="italic">{italicMatch[1]}</em>)
      remaining = remaining.slice(italicMatch[0].length)
      continue
    }

    // Links
    const linkMatch = remaining.match(/^\[([^\]]+)\]\(([^)]+)\)/)
    if (linkMatch) {
      elements.push(
        <a
          key={key++}
          href={linkMatch[2]}
          target="_blank"
          rel="noopener noreferrer"
          className="text-indigo-400 hover:text-indigo-300 underline underline-offset-2"
        >
          {linkMatch[1]}
        </a>
      )
      remaining = remaining.slice(linkMatch[0].length)
      continue
    }

    // Headers (## etc at start of line)
    const headerMatch = remaining.match(/^(#{1,6})\s+(.+?)(?:\n|$)/)
    if (headerMatch && (key === 0 || elements[elements.length - 1]?.props?.children?.endsWith?.('\n'))) {
      const level = headerMatch[1].length
      const headerClasses: Record<number, string> = {
        1: 'text-2xl font-bold mt-4 mb-2',
        2: 'text-xl font-semibold mt-3 mb-2',
        3: 'text-lg font-semibold mt-2 mb-1',
        4: 'text-base font-semibold mt-2 mb-1',
        5: 'text-sm font-semibold mt-1',
        6: 'text-sm font-medium mt-1',
      }
      elements.push(
        <div key={key++} className={headerClasses[level] || 'font-semibold'}>
          {headerMatch[2]}
        </div>
      )
      remaining = remaining.slice(headerMatch[0].length)
      continue
    }

    // List items
    const listMatch = remaining.match(/^(\n)?[-*]\s+(.+?)(?:\n|$)/)
    if (listMatch) {
      elements.push(
        <div key={key++} className="flex items-start gap-2 my-1">
          <span className="text-indigo-400 mt-1">•</span>
          <span>{listMatch[2]}</span>
        </div>
      )
      remaining = remaining.slice(listMatch[0].length)
      continue
    }

    // Numbered list
    const numListMatch = remaining.match(/^(\n)?\d+\.\s+(.+?)(?:\n|$)/)
    if (numListMatch) {
      elements.push(
        <div key={key++} className="flex items-start gap-2 my-1 ml-2">
          <span>{numListMatch[2]}</span>
        </div>
      )
      remaining = remaining.slice(numListMatch[0].length)
      continue
    }

    // Regular text - consume until next special character or end
    const textMatch = remaining.match(/^[^`*\[\n#-]+/)
    if (textMatch) {
      elements.push(<span key={key++}>{textMatch[0]}</span>)
      remaining = remaining.slice(textMatch[0].length)
      continue
    }

    // Default: single character
    elements.push(<span key={key++}>{remaining[0]}</span>)
    remaining = remaining.slice(1)
  }

  return elements
}

export default MarkdownRenderer
