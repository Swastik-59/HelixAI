#!/bin/bash
#
# HelixAI - Start All Services
# Usage: ./start.sh [--no-desktop] [--stop]
#

set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Global
COMPOSE_CMD=""

log() { echo -e "${GREEN}[HelixAI]${NC} $1"; }
warn() { echo -e "${YELLOW}[HelixAI]${NC} $1"; }
error() { echo -e "${RED}[HelixAI]${NC} $1"; }

# Load env vars from .env if present
load_dotenv() {
    if [ -f ".env" ]; then
        set -a
        # shellcheck disable=SC1091
        source ".env"
        set +a
    fi
}

# Discover docker compose command (plugin or standalone)
detect_compose() {
    if [ -n "$COMPOSE_CMD" ]; then
        return 0
    fi

    if command -v docker &> /dev/null && docker compose version &> /dev/null; then
        COMPOSE_CMD="docker compose"
    elif command -v docker-compose &> /dev/null; then
        COMPOSE_CMD="docker-compose"
    else
        error "docker compose/docker-compose is required. Install Docker Desktop or Docker Engine with the compose plugin."
        exit 1
    fi
}

# Ensure Docker daemon is running; try to start if stopped
ensure_docker_running() {
    if docker info > /dev/null 2>&1; then
        return 0
    fi

    warn "Docker daemon is not running. Attempting to start it..."

    if command -v systemctl > /dev/null 2>&1 && systemctl list-unit-files | grep -q "docker.service"; then
        sudo systemctl start docker || {
            error "Failed to start docker daemon automatically. Please start it manually (e.g., sudo systemctl start docker) and re-run."
            exit 1
        }
    else
        error "Docker daemon is stopped and could not be started automatically. Please start Docker and re-run."
        exit 1
    fi

    if ! docker info > /dev/null 2>&1; then
        error "Docker daemon still not running after start attempt."
        exit 1
    fi
}

# Parse arguments
NO_DESKTOP=false
STOP_ALL=false
for arg in "$@"; do
    case $arg in
        --no-desktop) NO_DESKTOP=true ;;
        --stop) STOP_ALL=true ;;
    esac
done

# Stop all services
stop_all() {
    log "Stopping all HelixAI services..."
    
    # Kill workers
    pkill -f "python.*workers\." 2>/dev/null && log "Stopped workers" || true
    
    # Kill orchestrator
    pkill -f "uvicorn orchestrator.main:app" 2>/dev/null && log "Stopped orchestrator" || true
    
    # Kill desktop app
    pkill -f "vite.*helixai-desktop" 2>/dev/null || true
    pkill -f "electron.*helixai" 2>/dev/null && log "Stopped desktop app" || true
    
    # Stop docker containers (optional)
    if command -v docker &> /dev/null || command -v docker-compose &> /dev/null; then
        detect_compose
        $COMPOSE_CMD stop 2>/dev/null && log "Stopped Docker containers" || true
    fi
    
    log "All services stopped."
    exit 0
}

if [ "$STOP_ALL" = true ]; then
    stop_all
fi

# Check prerequisites
check_prereqs() {
    log "Checking prerequisites..."
    
    # Check Python venv
    if [ ! -d "venv" ]; then
        error "Python venv not found. Run: python3 -m venv venv && pip install -r requirements.txt"
        exit 1
    fi
    
    # Check node_modules
    if [ ! -d "desktop/node_modules" ]; then
        warn "Desktop node_modules not found. Installing..."
        cd desktop && npm install && cd ..
    fi
    
    # Check Docker
    if ! command -v docker &> /dev/null; then
        error "Docker not installed"
        exit 1
    fi

    # curl is needed for health checks
    if ! command -v curl > /dev/null 2>&1; then
        error "curl is required for service health checks. Please install curl."
        exit 1
    fi

    detect_compose
}

# Start Docker daemon and containers (PostgreSQL, Redis, Qdrant)
start_docker() {
    log "Ensuring Docker is running..."
    ensure_docker_running
    detect_compose

    log "Starting Docker containers (PostgreSQL, Redis, Qdrant)..."
    $COMPOSE_CMD up -d postgres redis qdrant
    
    # Wait for services to be ready
    log "Waiting for PostgreSQL..."
    postgres_ready=false
    for i in {1..30}; do
        if $COMPOSE_CMD exec -T postgres pg_isready -U helixai &>/dev/null; then
            postgres_ready=true
            break
        fi
        sleep 1
    done
    if [ "$postgres_ready" = false ]; then
        error "PostgreSQL failed to become ready. Check docker logs helixai-postgres."
        exit 1
    fi
    
    log "Waiting for Redis..."
    redis_ready=false
    for i in {1..20}; do
        if $COMPOSE_CMD exec -T redis redis-cli ping &>/dev/null; then
            redis_ready=true
            break
        fi
        sleep 1
    done
    if [ "$redis_ready" = false ]; then
        error "Redis failed to become ready. Check docker logs helixai-redis."
        exit 1
    fi

    log "Waiting for Qdrant..."
    qdrant_ready=false
    for i in {1..30}; do
        if curl -sf http://localhost:6333/ > /dev/null 2>&1; then
            qdrant_ready=true
            break
        fi
        sleep 1
    done
    if [ "$qdrant_ready" = false ]; then
        error "Qdrant failed to become ready. Check docker logs helixai-qdrant."
        exit 1
    fi
    
    log "Docker containers ready!"
}

# Start Orchestrator
start_orchestrator() {
    log "Starting Orchestrator..."
    load_dotenv
    source venv/bin/activate
    
    # Kill existing if running
    pkill -f "uvicorn orchestrator.main:app" 2>/dev/null || true
    sleep 1
    
    # Start in background
    nohup uvicorn orchestrator.main:app --host 0.0.0.0 --port 8000 > /tmp/helixai_orchestrator.log 2>&1 &
    
    # Wait for it to be ready
    for i in {1..30}; do
        if curl -s http://localhost:8000/health &>/dev/null; then
            log "Orchestrator ready at http://localhost:8000"
            return 0
        fi
        sleep 1
    done
    
    error "Orchestrator failed to start. Check /tmp/helixai_orchestrator.log"
    exit 1
}

# Start Workers
start_workers() {
    log "Starting Workers..."
    load_dotenv
    source venv/bin/activate
    
    # Kill existing workers
    pkill -f "python.*workers\." 2>/dev/null || true
    sleep 1
    
    # Clear Redis streams for clean start
    if command -v redis-cli > /dev/null 2>&1; then
        redis-cli DEL helixai:llm helixai:tool helixai:rag helixai:tasks &>/dev/null || true
    elif [ -n "$COMPOSE_CMD" ]; then
        $COMPOSE_CMD exec -T redis redis-cli DEL helixai:llm helixai:tool helixai:rag helixai:tasks &>/dev/null || true
    else
        warn "Redis CLI not found; skipping stream cleanup."
    fi
    
    # Start LLM Worker
    nohup python -m workers.llm_worker.llm_worker > /tmp/helixai_llm_worker.log 2>&1 &
    log "LLM Worker started (log: /tmp/helixai_llm_worker.log)"
    
    # Start Tool Worker
    if [ -f "workers/tools_worker/tool_worker.py" ]; then
        nohup python -m workers.tools_worker.tool_worker > /tmp/helixai_tool_worker.log 2>&1 &
        log "Tool Worker started (log: /tmp/helixai_tool_worker.log)"
    fi
    
    # Start RAG Worker (optional)
    if [ -f "workers/rag_worker/rag_worker.py" ]; then
        nohup python -m workers.rag_worker.rag_worker > /tmp/helixai_rag_worker.log 2>&1 &
        log "RAG Worker started (log: /tmp/helixai_rag_worker.log)"
    fi
    
    # Start Voice Worker (optional)
    if [ -f "workers/voice_worker/voice_worker.py" ]; then
        nohup python -m workers.voice_worker.voice_worker > /tmp/helixai_voice_worker.log 2>&1 &
        log "Voice Worker started (log: /tmp/helixai_voice_worker.log)"
    fi
    
    sleep 2
    log "Workers ready!"
}

# Start Desktop App
start_desktop() {
    if [ "$NO_DESKTOP" = true ]; then
        log "Skipping desktop app (--no-desktop flag)"
        return 0
    fi
    
    log "Starting Desktop App..."
    cd desktop
    
    # Kill existing
    pkill -f "vite.*5173" 2>/dev/null || true
    
    # Start Electron app
    nohup npm run dev > /tmp/helixai_desktop.log 2>&1 &
    
    sleep 3
    log "Desktop app starting... (log: /tmp/helixai_desktop.log)"
    cd ..
}

# Print status
print_status() {
    echo ""
    echo -e "${BLUE}═══════════════════════════════════════════════════════════${NC}"
    echo -e "${GREEN}  🧬 HelixAI is running!${NC}"
    echo -e "${BLUE}═══════════════════════════════════════════════════════════${NC}"
    echo ""
    echo -e "  ${YELLOW}Services:${NC}"
    echo -e "    • Orchestrator API: ${GREEN}http://localhost:8000${NC}"
    echo -e "    • API Docs:         ${GREEN}http://localhost:8000/docs${NC}"
    echo -e "    • Health Check:     ${GREEN}http://localhost:8000/health${NC}"
    echo -e "    • Metrics:          ${GREEN}http://localhost:8000/metrics${NC}"
    echo -e "    • Qdrant:           ${GREEN}http://localhost:6333${NC}"
    echo ""
    echo -e "  ${YELLOW}Logs:${NC}"
    echo -e "    • Orchestrator: tail -f /tmp/helixai_orchestrator.log"
    echo -e "    • LLM Worker:   tail -f /tmp/helixai_llm_worker.log"
    echo -e "    • Tool Worker:  tail -f /tmp/helixai_tool_worker.log"
    echo -e "    • RAG Worker:   tail -f /tmp/helixai_rag_worker.log"
    echo -e "    • Voice Worker: tail -f /tmp/helixai_voice_worker.log"
    echo -e "    • Desktop:      tail -f /tmp/helixai_desktop.log"
    echo ""
    echo -e "  ${YELLOW}Commands:${NC}"
    echo -e "    • Stop all:     ${GREEN}./start.sh --stop${NC}"
    echo -e "    • Backend only: ${GREEN}./start.sh --no-desktop${NC}"
    echo ""
    echo -e "${BLUE}═══════════════════════════════════════════════════════════${NC}"
}

# Main
main() {
    echo ""
    echo -e "${BLUE}🧬 HelixAI Startup Script${NC}"
    echo ""
    
    check_prereqs
    start_docker
    start_orchestrator
    start_workers
    start_desktop
    print_status
}

main
