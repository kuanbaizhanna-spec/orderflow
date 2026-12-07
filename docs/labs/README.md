# Зертханалық жұмыстар — «IT-жобаларды басқару», 2026

Орындаған: **Хуанбай Жанна**, АЖ-45 · Жоба: **OrderFlow**

Әр жұмыстың түпнұсқасы (Word) және браузерде оқуға арналған нұсқасы (Markdown) берілген. Соңғы бағанда — жұмыстағы шешім жобаның кодында қай жерде іске асқаны.

| № | Тақырып | Оқу | Түпнұсқа | Кодтағы іске асуы |
|---|---|---|---|---|
| 2 | Жеткізу моделін таңдау және жұмыс кеңістігін ұйымдастыру | [MD](LZ-02-zhetkizu-modeli.md) | [DOCX](LZ-02-zhetkizu-modeli.docx) | GitHub репозиторийі, Pull Request және CI арқылы жұмыс |
| 3 | Бизнес-кейс, қаржылық модель және жоба жарғысы | [MD](LZ-03-biznes-keis-zhargy.md) | [DOCX](LZ-03-biznes-keis-zhargy.docx) | Мақсаттар: жоғалған тапсырыс 8% → 0% (тапсырыс тек сайт арқылы, тақта, «мерзімі өтті» белгісі), есеп 30 мин → 2 мин ([report](../../app/templates/report.html)) |
| 4 | Story map, бэклог және функционалдық емес талаптар | [MD](LZ-04-story-map-backlog-nfr.md) | [DOCX](LZ-04-story-map-backlog-nfr.docx) | Тапсырыс түрлері (зал / алып кету / жеткізу), мекенжай, курьер рөлі, мәртебе тізбегі, уақыт белгілері |
| 5 | WBS, релиз жоспары және тәуелділіктер картасы | [MD](LZ-05-wbs-reliz-zhospary.md) | [DOCX](LZ-05-wbs-reliz-zhospary.docx) | Git тарихындағы кезеңдер: қаңқа → auth → AI → тақта → есеп → жеткізу → төлем |
| 6 | Мерзімді ықтималдықпен болжау (Монте-Карло) | [MD](LZ-06-monte-karlo.md) | [DOCX](LZ-06-monte-karlo.docx) | Болжам мен нақты факт — қорғау презентациясында |
| 7 | Тәуекелдер реестрі, threat modeling, сәйкестік чек-листі | [MD](LZ-07-taueketter-threat-model.md) | [DOCX](LZ-07-taueketter-threat-model.docx) | R-08: 5 қате кіруден кейін бұғат, хэш, CSRF, рөлдер, аудит ([auth.py](../../app/auth.py)); карта деректері сақталмайды |
| 8 | SOW, SLA/SLO, error budget және жоба бюджеті | [MD](LZ-08-sow-sla-budget.md) | [DOCX](LZ-08-sow-sla-budget.docx) | `/health` маршруты және Uptime Kuma ([docker-compose.yml](../../docker-compose.yml)) |
| 9 | Нақты жобада екі спринтті симуляциялау | [MD](LZ-09-eki-sprint.md) | [DOCX](LZ-09-eki-sprint.docx) | Спринт инкременттері — коммиттер тарихы |
| 10 | CI/CD-пайплайны және DORA дашборды | [MD](LZ-10-ci-cd-dora.md) | [DOCX](LZ-10-ci-cd-dora.docx) | [ci.yml](../../.github/workflows/ci.yml): ruff → pytest (≥ 70%) → pip-audit → Docker → `/health`; DORA — [GitHub Actions](https://github.com/kuanbaizhanna-spec/orderflow/actions) |
| 12 | AI-функция жоспары: бағалау, құны және тәуекелдері | [MD](LZ-12-ai-funkcia-zhospary.md) | [DOCX](LZ-12-ai-funkcia-zhospary.docx) | AI-көмекші: ережеге негізделген baseline ([parser.py](../../app/parser.py), [ADR-003](../adr/ADR-003-ai-baseline.md)) |
| 13 | Жеке ЖИ-ассистент | [MD](LZ-13-ai-assistent.md) | [DOCX](LZ-13-ai-assistent.docx) | `/api/orders` — күндік қорытындыға арналған JSON |

Markdown нұсқалары Word файлдарынан автоматты түрде жасалған (pandoc). Пішімі біршама өзгеше болуы мүмкін, түпнұсқа — DOCX.
