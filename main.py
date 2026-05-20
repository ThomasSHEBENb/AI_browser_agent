import asyncio
import sys
from langchain_core.messages import HumanMessage
import traceback # <--- НОВЫЙ ИМПОРТ
# Импортируем наши написанные модули
from browser.core import init_browser
from agent.graph import create_browser_graph


sys.setrecursionlimit(5000)
async def main():
    print("🚀 Инициализация браузера Playwright...")
    # 1. Запускаем браузер с сохранением сессии
    context, page = await init_browser()
    print("✅ Браузер успешно запущен!")

    # 2. Собираем граф агента, передавая ему активную страницу
    print("⚙️ Компиляция AI-агента...")
    agent_app = create_browser_graph(context, page)
    
    print("\n" + "="*50)
    print("🤖 AI Browser Agent готов к работе!")
    print("Вводите задачи текстом. Для выхода введите 'exit' или 'quit'.")
    print("="*50 + "\n")

    # Инициализируем историю сообщений
    dialogue_context = []

    while True:
        try:
            user_input = input("\n[Вы]: ")
            if user_input.lower() in ['exit', 'quit']:
                await context.close()
                break
            if not user_input.strip():
                continue

            task_messages = list(dialogue_context) + [HumanMessage(content=user_input)]
            
            state = {
                "messages": task_messages,
                "raw_dom": "",
                "filtered_dom": "",
                "screenshot": ""
            }
            print("[Агент начинает работу...]")
            
            final_state = None
            async for event in agent_app.astream(state):
                for node_name, node_state in event.items():
                    if node_name == "agent":
                        last_message = node_state["messages"][-1]
                        if last_message.content:
                            print(f"\n🤖 [Агент]: {last_message.content}")
                        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
                            for tool in last_message.tool_calls:
                                print(f" 🛠️  [Действие]: {tool['name']} -> {tool['args']}")
                    elif node_name == "action_executor":
                        last_message = node_state["messages"][-1]
                        print(f" ✅ [Результат]: {last_message.content}")
                
                final_state = event
            
            if final_state:
                last_node_output = list(final_state.values())[0]
                if "messages" in last_node_output:
                    final_agent_response = last_node_output["messages"][-1]
                    dialogue_context.append(HumanMessage(content=user_input))
                    dialogue_context.append(final_agent_response)
                    
            print("\n🧹 Логи шагов очищены. Агент готов к следующей изолированной команде!")

        except Exception as e:
            # МАГИЯ ЗДЕСЬ: Теперь питон выдаст нам всю подноготную ошибки!
            print(f"\n❌ [Ошибка]: {e}")
            print("\n=== ПОЛНЫЙ СТЭК-ТРЕЙС ОШИБКИ ===")
            traceback.print_exc()
            print("===================================")

if __name__ == "__main__":
    asyncio.run(main())