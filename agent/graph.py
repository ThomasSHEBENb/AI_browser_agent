import os
from dotenv import load_dotenv
import asyncio
from urllib.parse import urlparse
from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, ToolMessage, HumanMessage
from langgraph.graph import StateGraph, END
from playwright.async_api import Page, BrowserContext

from .state import AgentState
from .tools import browser_tools
from browser.dom_parser import parse_dom_and_get_snapshot

load_dotenv()

# Основная мультимодальная модель
llm = ChatOpenAI(
    model="google/gemini-3-flash-preview", 
    api_key=os.getenv("OPENROUTER_API_KEY"),
    base_url="https://openrouter.ai/api/v1",
    temperature=0.0
)
llm_with_tools = llm.bind_tools(browser_tools)


def create_browser_graph(context: BrowserContext, page: Page):
    """Сборка графа агента с поддержкой контекста браузера."""

    async def node_dom_parser(state: AgentState):
        """Читает сырой DOM, проверяет наличие капчи, делает скриншот и защищает от крашей."""
        nonlocal page  # Позволяет перепривязывать активную страницу для всего графа
        
        # ══════════════════════════════════════════════════════════
        # --- СИСТЕМА АНТИ-КРАША (ЗАЩИТА ОТ ДЕЙСТВИЙ ПОЛЬЗОВАТЕЛЯ) ---
        # ══════════════════════════════════════════════════════════
        
        # 1. ВОСКРЕШЕНИЕ: Если пользователь или скрипт закрыл текущую вкладку
        if page.is_closed():
            print("\n⚠️ [Защита]: Активная вкладка закрыта! Восстановление сессии агента...")
            page = await context.new_page()
            
            last_url = state.get("current_url")
            if last_url:
                await page.goto(last_url)
            else:
                await page.goto("https://mail.google.com/")
            await asyncio.sleep(1)

        # 2. ПЕРЕХВАТ ФОКУСА: Если открылась новая вкладка (пользователем или сайтом)
        if len(context.pages) > 0:
            latest_page = context.pages[-1]
            if latest_page != page and not latest_page.is_closed():
                print("\n        print(dom_data.get('dom_snapshot_for_llm', ''))")
                print("==============================\n")
                print("\n🔄 [Защита]: Обнаружена новая активная вкладка. Переключаю фокус...")
                page = latest_page
                await page.bring_to_front()

        # ══════════════════════════════════════════════════════════

        is_captcha = False
        current_url = page.url.lower()
        
        # 1. Если нас явно выкинуло на страницу блокировки Google
        if "google.com/sorry" in current_url or "challenge" in current_url:
            is_captcha = True
            
        # 2. Если мы на обычной странице регистрации Google, игнорируем скрытые фоновые фреймы рекапчи
        elif "accounts.google.com" in current_url:
            is_captcha = False
            
        else:
            # 3. Для всех остальных сайтов оставляем жесткую проверку фреймов
            for frame in page.frames:
                frame_url = frame.url.lower()
                if "recaptcha" in frame_url or "hcaptcha" in frame_url or "turnstile" in frame_url:
                    is_captcha = True
                    break
        
        if is_captcha:
            print("\n" + "🔴"*20)
            print("🚨 [ВНИМАНИЕ]: Обнаружена КАПЧА или защита от ботов!")
            print("👉 Перейдите в окно браузера и решите её вручную.")
            print("🔴"*20)
            
            await asyncio.to_thread(input, "\n[НАЖМИТЕ ENTER ЗДЕСЬ], когда пройдете капчу, чтобы агент продолжил работу: ")
            print("✅ Продолжаем работу агента...")
            await asyncio.sleep(2)

        dom_data = await parse_dom_and_get_snapshot(page)
        
        
        return {
            "current_url": page.url,
            "raw_dom": dom_data.get('dom_snapshot_for_llm', ''),
            "screenshot": dom_data.get('screenshot', '')
        }

    async def node_agent(state: AgentState):
        messages = state.get("messages", [])
        raw_dom = state.get("raw_dom", "") 
        screenshot_b64 = state.get("screenshot", "")
        history = state.get("action_history", [])
        history_text = "\n".join(history[-10:]) if history else "Действий ещё не было"
        
        dynamic_system_prompt = SystemMessage(content=f"""
        Ты агент-исполнитель, управляющий браузером через скриншоты и DOM-дерево.
        Текущий URL: {state.get('current_url')}

        DOM-ДЕРЕВО СТРАНИЦЫ:
        {raw_dom}
        
        ИСТОРИЯ ПОСЛЕДНИХ ДЕЙСТВИЙ (не повторяй то, что уже не сработало):
        {history_text}

        ═══════════════════════════════════════
        ЦИКЛ РАБОТЫ (повторяй до завершения):

        1. ОЦЕНИ СКРИНШОТ
        Что сейчас на экране? Что изменилось после последнего действия?
        Задача выполнена? → Если ДА и это ВИДНО на экране — ответь текстом, не вызывай инструменты.

        2. ОПРЕДЕЛИ СЛЕДУЮЩИЙ ШАГ
        Какое ОДНО действие приближает к цели прямо сейчас?
        Если нужна кнопка — ищи её в DOM по aria-label, data-tooltip, тексту.
        Если нужен ввод — ищи поле input/textarea.

        3. ВЫПОЛНИ ДЕЙСТВИЕ
        Вызови ОДИН инструмент с существующим ID из DOM.
        Не придумывай ID. Не повторяй тот же ID дважды подряд.

        ═══════════════════════════════════════
        ПРАВИЛА:

        - Одно действие за шаг — никогда не вызывай несколько инструментов сразу.
        - Верификация обязательна — не объявляй задачу выполненной, 
          пока изменение НЕ ВИДНО на скриншоте (элемент исчез, текст изменился, 
          страница обновилась, появилось подтверждение).
        - Если действие не дало эффекта — ищи другой элемент, не повторяй тот же.
        - Чекбоксы в DOM помечены префиксом ☑️ [CHECKBOX] — используй их для выделения.
        - Для всех остальных действий (кнопки, ссылки, поля) — ищи по смыслу в DOM.
        - ВАЖНО: Перед вызовом инструмента, ОБЯЗАТЕЛЬНО напиши текстовое рассуждение (почему ты выбрал этот ID и что ты ожидаешь увидеть после клика).
        """)
        
        # Динамически собираем контент (Защита от ошибки 400)
        vision_content = [
            {
                "type": "text", 
                "text": "Оцени текущее состояние экрана на скриншоте и вызови ОДИН инструмент для продолжения работы. Если на картинке видно, что задача выполнена, сообщи об этом текстом."
            }
        ]
        
        # Если скриншот успешно сделан, прикрепляем его
        if screenshot_b64:
            vision_content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{screenshot_b64}"}
            })
        else:
            # Если скриншот упал по таймауту, предупреждаем агента
            vision_content[0]["text"] += "\n[ВНИМАНИЕ]: Скриншот недоступен из-за ошибки браузера. Принимай решение опираясь ТОЛЬКО на текст DOM-дерева!"
            
        vision_message = HumanMessage(content=vision_content)
        
        full_context = [dynamic_system_prompt] + list(messages) + [vision_message]
        
        response = await llm_with_tools.ainvoke(full_context)
        return {"messages": [response]}

    async def node_action_executor(state: AgentState):
        import asyncio
        from urllib.parse import urlparse
        last_message = state["messages"][-1]
        tool_results = []
        
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            call = last_message.tool_calls[0]
            tool_name = call["name"]
            args = call["args"]
            try:
                if tool_name == "navigate":
                    await page.goto(args["url"])
                    result = f"Successfully navigated to {args['url']}"
                    
                elif tool_name in ["click_element", "type_text"]:
                    element_id = str(args["element_id"]).strip("[] ")
                    
                    if not element_id.isdigit():
                        result = (
                            f"ОШИБКА: ID '{element_id}' недопустим. "
                            f"Используй ТОЛЬКО числовые ID из DOM-дерева."
                        )
                        tool_results.append(ToolMessage(content=result, tool_call_id=call["id"]))
                        action_summary = f"[Шаг {len(state.get('action_history', []))+1}] ОШИБКА: Неверный формат ID"
                        return {
                            "messages": tool_results,
                            "action_history": [action_summary],
                            "step_count": state.get("step_count", 0) + 1
                        }

                    # ══════════════════════════════════════════════════════════
                    # --- ПЕРЕХВАТЧИК ДЕЙСТВИЙ ДЛЯ ОДОБРЕНИЯ РУКАМИ (HITL) ---
                    # ══════════════════════════════════════════════════════════
                    
                    # Ищем текстовое описание элемента в сыром DOM, чтобы показать пользователю
                    element_desc = "Описание элемента не найдено в DOM"
                    raw_dom = state.get("raw_dom", "")
                    for line in raw_dom.split('\n'):
                        if line.strip().startswith(f"[{element_id}]"):
                            element_desc = line.strip()
                            break
                    
                    print("\n" + "✋ " * 20)
                    if tool_name == "click_element":
                        print(f"🤖 АГЕНТ ХОЧЕТ КЛИКНУТЬ: {element_desc}")
                    else:
                        print(f"🤖 АГЕНТ ХОЧЕТ ВВЕСТИ ТЕКСТ '{args.get('text')}' В: {element_desc}")
                        
                    user_choice = await asyncio.to_thread(
                        input, "👉 Нажмите ENTER для ОДОБРЕНИЯ или введите 'skip' для ОТМЕНЫ действия: "
                    )
                    print("✋ " * 20 + "\n")
                    
                    # Если пользователь заблокировал действие
                    if user_choice.strip().lower() == 'skip':
                        result = f"Действие заблокировано пользователем. Клик по ID {element_id} отменен."
                        tool_results.append(ToolMessage(content=result, tool_call_id=call["id"]))
                        
                        # Возвращаем управление, агент увидит, что действие запрещено, и попробует другое
                        action_summary = f"[Шаг {len(state.get('action_history', []))+1}] Действие отменено пользователем"
                        return {
                            "messages": tool_results,
                            "action_history": [action_summary],
                            "step_count": state.get("step_count", 0) + 1
                        }
                    # ══════════════════════════════════════════════════════════

                    locator = page.locator(f'[data-ai-id="{element_id}"]').first
                    
                    if tool_name == "click_element":
                        url_before_click = page.url
                        try:
                            await locator.click(timeout=3000, force=False) 
                        except Exception as e:
                            result = f"ОШИБКА КЛИКА: Элемент {element_id} невидим или перекрыт. Ошибка: {str(e)}"
                            tool_results.append(ToolMessage(content=result, tool_call_id=call["id"]))
                            action_summary = f"[Шаг {len(state.get('action_history', []))+1}] ОШИБКА: Не удалось кликнуть {element_id}"
                            return {
                                "messages": tool_results,
                                "action_history": [action_summary],
                                "step_count": state.get("step_count", 0) + 1
                            }
                        
                        await asyncio.sleep(0.7)
                        url_after_click = page.url

                        host_before = urlparse(url_before_click).netloc
                        host_after = urlparse(url_after_click).netloc

                        if host_before != host_after:
                            await page.go_back()
                            await asyncio.sleep(0.5)
                            result = f"Clicked {element_id} caused external navigation. Went back."
                        else:
                            result = f"Clicked {element_id}. Current URL: {page.url}"
                    else:
                        await locator.fill(args["text"], timeout=3000)
                        await locator.press("Enter")
                        await asyncio.sleep(0.5) 
                        result = f"Typed text into element {element_id} and pressed Enter"
                     
            except Exception as e:
                result = f"Error executing {tool_name}: {str(e)}"
                
            tool_results.append(ToolMessage(content=result, tool_call_id=call["id"]))
            
            if len(last_message.tool_calls) > 1:
                for skipped_call in last_message.tool_calls[1:]:
                    tool_results.append(ToolMessage(
                        content="Action skipped. Please evaluate the new DOM state before proceeding.", 
                        tool_call_id=skipped_call["id"]
                    ))
        
        action_summary = f"[Шаг {len(state.get('action_history', []))+1}] {tool_name}(id={args.get('element_id', args.get('url', ''))}) → {result[:100]}"

        return {
            "messages": tool_results,
            "action_history": [action_summary],
            "step_count": state.get("step_count", 0) + 1
        }

    def should_continue(state: AgentState):
        if state.get("step_count", 0) >= 15:
            print("\n⚠️ Достигнут лимит шагов (15). Агент остановлен.")
            return END
        
        last_message = state["messages"][-1]
        if hasattr(last_message, "tool_calls") and last_message.tool_calls:
            return "action_executor"
        return END

    # СБОРКА ГРАФА
    workflow = StateGraph(AgentState)
    
    workflow.add_node("dom_parser", node_dom_parser)
    workflow.add_node("agent", node_agent)
    workflow.add_node("action_executor", node_action_executor)
    
    workflow.set_entry_point("dom_parser")
    workflow.add_edge("dom_parser", "agent")
    
    workflow.add_conditional_edges(
        "agent",
        should_continue,
        {
            "action_executor": "action_executor",
            END: END
        }
    )
    workflow.add_edge("action_executor", "dom_parser")
    
    return workflow.compile()