from core.agents.base_agent import BaseAgent

from core.planning.workflow_graph import WorkflowGraph
from core.planning.workflow_node import WorkflowNode


class PlannerAgent(BaseAgent):

    def __init__(
        self,
        mistral_service=None,
        reasoning_service=None,
        context_resolver_service=None,
        task_pattern_service=None,
        get_active_user_id=None,
        **kwargs
    ):

        super().__init__(
            name="planner_agent",
            **kwargs
        )

        self.mistral_service = (
            mistral_service
        )

        self.reasoning_service = (
            reasoning_service
        )

        self.context_resolver_service = (
            context_resolver_service
        )

        self.task_pattern_service = (
            task_pattern_service
        )

        self.get_active_user_id = get_active_user_id

        self.capabilities = [
            "planning",
            "workflow_generation"
        ]

        self.subscriptions = [
            "goal.created",
            "workflow.failed",
            "runtime.recovery_required"
        ]

    async def initialize(self):

        self.state["status"] = "ready"

        print(
            "[PlannerAgent] Initialized"
        )

    async def handle_event(
        self,
        event
    ):

        event_type = event.get(
            "type"
        )

        print(
            f"[PlannerAgent] Event: {event_type}"
        )

        # =====================================
        # GOAL CREATED
        # =====================================

        if event_type == "goal.created":

            data = event.get(
                "data",
                {}
            )

            goal = data.get(
                "goal"
            )
            uid = data.get("user_id")
            channel = data.get("channel") or "hud"

            if goal:

                await self.plan_goal(
                    goal,
                    user_id=uid,
                    channel=channel,
                )

        # =====================================
        # RUNTIME RECOVERY
        # =====================================

        elif event_type == "runtime.recovery_required":

            print(
                "[PlannerAgent] "
                "Recovery planning triggered"
            )

            await self.emit_event(

                "workflow.recovery.started",

                {
                    "source":
                    "planner_agent"
                }

            )

    async def execute(
        self,
        task
    ):

        print(
            f"[PlannerAgent] Task: {task}"
        )

    async def plan_goal(
        self,
        goal,
        user_id=None,
        channel: str = "hud",
    ):

        print(
            f"[PlannerAgent] Planning goal: {goal}"
        )

        uid = user_id or (self.get_active_user_id() if self.get_active_user_id else None)
        original_goal = goal
        resolved_goal = goal

        # Check if the goal is an actionable task vs a pure knowledge question
        action_indicators = [
            "open ", "launch ", "create ", "search ", "write ", "play ",
            "set ", "mute ", "take ", "start ", "close ", "save ", "note ",
            "generate ", "make ", "run ", "build ", "cheyyi"
        ]
        is_action_goal = any(verb in resolved_goal.lower() for verb in action_indicators) or any(
            sep in resolved_goal.lower() for sep in [" and ", " then ", " also ", " after "]
        )

        # =====================================
        # LONG-TERM MEMORY RECALL (For Questions)
        # =====================================
        if not is_action_goal and self.memory_engine and uid:
            recalled = self.memory_engine.recall(uid, resolved_goal, top_k=4)
            memories = recalled.get("memories") or []
            if memories:
                print("[PlannerAgent] Memory recall hit")
                if self.reasoning_service:
                    answer = await self.reasoning_service.answer_from_memory(
                        original_goal,
                        recalled.get("summary", ""),
                    )
                    print("\n==============================")
                    print("[AIVA MEMORY ANSWER]")
                    print(answer)
                    print("==============================\n")
                    self.memory_engine.observe(
                        uid,
                        {"user": original_goal, "assistant": answer, "channel": "hud"},
                    )
                    return

        # =====================================
        # LEARNED PROCEDURAL MACRO RECALL (<50ms)
        # =====================================
        proc_match = (
            self.memory_engine.match_procedure(uid, resolved_goal)
            if self.memory_engine and uid and hasattr(self.memory_engine, "match_procedure")
            else None
        )
        if proc_match and proc_match.get("steps") and isinstance(proc_match["steps"][0], dict):
            workflow = WorkflowGraph(
                workflow_id=f"workflow_{resolved_goal}",
                goal=resolved_goal,
                user_id=uid,
                channel=channel,
            )
            for idx, item in enumerate(proc_match["steps"]):
                node = WorkflowNode(
                    node_id=item.get("node_id") or f"step_{idx+1}",
                    action=item["action"],
                    parameters=item.get("parameters", {}),
                )
                workflow.add_node(node)
            for idx, item in enumerate(proc_match["steps"]):
                current_node = item.get("node_id") or f"step_{idx+1}"
                for dependency in item.get("dependencies", []):
                    workflow.connect_nodes(dependency, current_node)
            await self.emit_event(
                "workflow.generated",
                {
                    "goal": resolved_goal,
                    "original_goal": original_goal,
                    "user_id": uid,
                    "channel": channel,
                    "workflow": workflow,
                    "raw_workflow_data": {"workflow": proc_match["steps"]},
                    "source": "procedure",
                },
            )
            return

        # =====================================
        # MISTRAL WORKFLOW PLANNING
        # =====================================
        if not self.mistral_service:
            print(
                "[PlannerAgent] "
                "Mistral service missing"
            )
            return

        try:
            workflow_data = await (
                self.mistral_service
                .generate_workflow(
                    resolved_goal
                )
            )

            print(
                "\n=== WORKFLOW DATA ==="
            )
            print(
                workflow_data
            )
            print(
                "=====================\n"
            )

            workflow = WorkflowGraph(
                workflow_id=(
                    f"workflow_{resolved_goal}"
                ),
                goal=resolved_goal,
                user_id=uid,
                channel=channel,
            )

            # =====================================
            # CREATE WORKFLOW NODES
            # =====================================
            for item in workflow_data.get(
                "workflow",
                []
            ):
                node = WorkflowNode(
                    node_id=item[
                        "node_id"
                    ],
                    action=item[
                        "action"
                    ],
                    parameters=item.get(
                        "parameters",
                        {}
                    )
                )
                workflow.add_node(
                    node
                )

            # =====================================
            # CONNECT DEPENDENCIES
            # =====================================
            for item in workflow_data.get(
                "workflow",
                []
            ):
                current_node = item[
                    "node_id"
                ]
                for dependency in item.get(
                    "dependencies",
                    []
                ):
                    workflow.connect_nodes(
                        dependency,
                        current_node
                    )

            print(
                "[PlannerAgent] "
                "Workflow generated by Mistral"
            )

            # =====================================
            # EMIT WORKFLOW
            # =====================================
            await self.emit_event(
                "workflow.generated",
                {
                    "goal":
                    resolved_goal,
                    "original_goal":
                    original_goal,
                    "user_id": uid,
                    "channel": channel,
                    "workflow":
                    workflow,
                    "raw_workflow_data":
                    workflow_data,
                    "source":
                    "mistral"
                }
            )

        except Exception as error:
            print(
                "[PlannerAgent Error]",
                error
            )