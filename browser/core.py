import os
from playwright.async_api import async_playwright

async def init_browser():
    """
    Подключается по протоколу CDP к уже запущенному пользователем браузеру Edge.
    Игнорирует любые антибот-системы, так как использует реальный процесс браузера.
    """
    playwright_launcher = await async_playwright().start()
    
    print("🔌 Подключение к работающему инстансу Edge на порту 9222...")
    
    try:
        # Подключаемся к порту, который мы открыли на Шаге 1
        browser = await playwright_launcher.chromium.connect_over_cdp("http://127.0.0.1:9222")
        
        # У CDP-браузера контекст уже создан внутри самого процесса Edge
        context = browser.contexts[0]
        
        # Берем уже открытую вкладку (например, ту, где у тебя открыт Gmail)
        page = context.pages[0] if context.pages else await context.new_page()
        
        # Настраиваем таймаут
        page.set_default_navigation_timeout(30000)
        
        return context, page
        
    except Exception as e:
        print("\n❌ [Ошибка подключения CDP]:")
        print("Убедись, что окно Edge, запущенное на Шаге 1, открыто и порт 9222 доступен.")
        raise e