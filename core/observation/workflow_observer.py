import asyncio
from core.shared.logger import get_logger

logger = get_logger("WorkflowObserver")


class WorkflowObserver:
    def __init__(self, event_bus, memory_engine=None, get_active_user_id=None):
        self.event_bus = event_bus
        self.memory_engine = memory_engine
        self.get_active_user_id = get_active_user_id
        self.running = False
        self.pending_workflows = {}  # workflow_id -> {goal, workflow_data}

    async def start(self):
        """Starts observing workflow lifecycle events on the EventBus."""
        self.running = True
        logger.info("WorkflowObserver started and listening for workflow events.")

        self.event_bus.on("workflow.generated", self.handle_workflow_generated)
        self.event_bus.on("workflow.completed", self.handle_workflow_completed)
        self.event_bus.on("goal.completed", self.handle_goal_completed)

    async def handle_workflow_generated(self, event):
        """Caches generated workflow for pattern evaluation upon completion."""
        data = event.get("data", {})
        goal = data.get("goal") or data.get("original_goal") or ""
        workflow_obj = data.get("workflow")
        raw_workflow_data = data.get("raw_workflow_data")

        if not goal or not workflow_obj:
            return

        workflow_id = getattr(workflow_obj, "workflow_id", getattr(workflow_obj, "id", str(id(workflow_obj))))

        # Extract serializable node list
        nodes_list = []
        if raw_workflow_data and isinstance(raw_workflow_data, dict) and "workflow" in raw_workflow_data:
            nodes_list = raw_workflow_data["workflow"]
        elif hasattr(workflow_obj, "nodes"):
            for nid, n in workflow_obj.nodes.items():
                nodes_list.append({
                    "node_id": n.node_id,
                    "action": n.action,
                    "parameters": n.parameters,
                    "dependencies": list(n.dependencies)
                })

        if nodes_list:
            self.pending_workflows[workflow_id] = {
                "goal": goal,
                "workflow_data": {"workflow": nodes_list}
            }

    async def handle_workflow_completed(self, event):
        """Record verified successful workflow in the procedures layer."""
        data = event.get("data", {})
        workflow_id = data.get("workflow_id")

        if workflow_id and workflow_id in self.pending_workflows:
            item = self.pending_workflows.pop(workflow_id)
            goal = item["goal"]
            nodes = item["workflow_data"].get("workflow") or []
            uid = data.get("user_id") or (self.get_active_user_id() if self.get_active_user_id else None)
            if self.memory_engine and uid and hasattr(self.memory_engine, "upsert_procedure"):
                try:
                    steps = [n.get("action") for n in nodes if isinstance(n, dict) and n.get("action")]
                    if steps:
                        self.memory_engine.upsert_procedure(uid, goal, steps)
                except Exception as e:
                    logger.warning(f"Error recording procedure: {e}")

    async def handle_goal_completed(self, event):
        pass

    async def stop(self):
        self.running = False
