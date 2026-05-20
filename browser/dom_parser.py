from playwright.async_api import Page
import base64

async def parse_dom_and_get_snapshot(page: Page) -> dict:
    """
    Инжектирует JavaScript-скрипт прямо в страницу браузера.
    Размечает интерактивные элементы кастомным атрибутом 'data-ai-id',
    делает сжатый скриншот и возвращает словарь для контекста LLM.
    """
    js_script = """
    () => {
        let idCounter = 1;
        const elements = [];
        
        // Убрали [aria-label], чтобы не цеплять целые строки писем!
        const interactives = document.querySelectorAll(
            'a, button, input, select, textarea, ' +
            '[role="button"], [role="link"], [role="checkbox"], [role="menuitem"], ' +
            '[data-tooltip], ' +
            '[tabindex]:not([tabindex="-1"])'
        );
        
        interactives.forEach(el => {
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) return;
            
            const style = window.getComputedStyle(el);
            if (style.visibility === 'hidden' || style.display === 'none' || style.opacity === '0') return;

            const tag = el.tagName.toLowerCase();
            const role = el.getAttribute('role');
            
            let text = el.innerText 
            || el.value 
            || el.getAttribute('aria-label')
            || el.getAttribute('data-tooltip') 
            || el.alt 
            || el.title 
            || '';
            
            if (!text && (tag === 'a' || tag === 'button' || el.hasAttribute('role'))) {
                const img = el.querySelector('img');
                if (img) {
                    text = img.alt || img.title || 'Image Link';
                }
            }
            
            if (role === 'checkbox' || (tag === 'input' && el.type === 'checkbox')) {
                text = '☑️ [CHECKBOX] ' + text;
            }

            if (tag === 'img' && !text) text = 'Image';

            text = text.replace(/\\s+/g, ' ').trim().substring(0, 400);
            
            if (tag === 'a' && text.length < 3 && text !== 'Image Link') return;
            if (!text && tag !== 'input' && tag !== 'select' && tag !== 'img' && role !== 'checkbox') return;

            const elementId = idCounter++;
            el.setAttribute('data-ai-id', elementId.toString());

            const type = el.type ? ` type="${el.type}"` : '';
            const roleAttr = role ? ` role="${role}"` : '';
            
            elements.push(`[${elementId}] <${tag}${type}${roleAttr}> ${text}`);
        });
        
        if (elements.length > 250) {
            elements.splice(250);
            elements.push("... [ОСТАЛЬНЫЕ ЭЛЕМЕНТЫ СКРЫТЫ] ...");
        }
        
        return elements.join('\\n');
    }
    """
    
    try:
        # 1. Выполняем JS (Больше никаких рекурсий!)
        raw_dom = await page.evaluate(js_script)
        
        # 2. Жестко сжимаем скриншот, чтобы не убить Pydantic
        screenshot_bytes = await page.screenshot(
            type="jpeg", 
            quality=40, 
            scale="css",
            timeout=5000,           # Ждем максимум 5 секунд, затем падаем (раньше было 30с)
            animations="disabled"   # Не ждем окончания CSS-анимаций (очень помогает в Gmail)
        )
        screenshot_b64 = base64.b64encode(screenshot_bytes).decode('utf-8')
        
        # 3. Возвращаем всё вместе
        return {
            "dom_snapshot_for_llm": raw_dom,
            "screenshot": screenshot_b64
        }
        
    except Exception as e:
        print(f"\n❌ [Ошибка парсинга DOM или скриншота]: {str(e)}")
        return {
            "dom_snapshot_for_llm": "",
            "screenshot": ""
        }