# Параметры MSIX-пакета для Microsoft Store (подставляются вместо windows/msix.config.sh).
# Значения из Partner Center (Product management → Product identity) надо вписать ТОЧНО, иначе Store отклонит пакет:
#   Package/Identity/Name          -> MSIX_NAME_<редакция>   (отдельное приложение в Store — отдельное имя на каждую редакцию)
#   Package/Identity/Publisher     -> MSIX_PUBLISHER         (вида CN=xxxxxxxx-xxxx-…)
#   Package/Properties/PublisherDisplayName -> MSIX_PUBLISHER_DISPLAY
# До создания аккаунта стоят временные значения: пакет собирается и ставится для проверки, но в Store с ними отправлять нельзя.
MSIX_PUBLISHER="CN=FilterLabTest"
MSIX_PUBLISHER_DISPLAY="ffmpeg Filter Lab"
MSIX_NAME_basic="FilterLab.Basic"
MSIX_NAME_extended="FilterLab.Extended"
MSIX_NAME_expert="FilterLab.Expert"
MSIX_NAME_expert_plus="FilterLab.ExpertPlus"
# Имя приложения в Store (Display name) — то же, что вы зарезервировали в Partner Center.
MSIX_DISPLAY_basic="ffmpeg Filter Lab"
MSIX_DISPLAY_extended="ffmpeg Filter Lab Extended"
MSIX_DISPLAY_expert="ffmpeg Filter Lab Expert"
MSIX_DISPLAY_expert_plus="ffmpeg Filter Lab Expert Plus"
MSIX_DESCRIPTION="Помощник для подбора аудиофильтров ffmpeg на слух."
