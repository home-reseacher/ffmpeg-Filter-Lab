# Параметры MSIX-пакета для Microsoft Store (подставляются вместо windows/msix.config.sh).
# Значения из Partner Center (Product management → Product identity) надо вписать ТОЧНО, иначе Store отклонит пакет:
#   Package/Identity/Name          -> MSIX_NAME_<редакция>   (отдельное приложение в Store — отдельное имя на каждую редакцию)
#   Package/Identity/Publisher     -> MSIX_PUBLISHER         (вида CN=xxxxxxxx-xxxx-…)
#   Package/Properties/PublisherDisplayName -> MSIX_PUBLISHER_DISPLAY
# До создания аккаунта стоят временные значения: пакет собирается и ставится для проверки, но в Store с ними отправлять нельзя.
MSIX_PUBLISHER="CN=66353107-17A0-4002-B975-72B4C1F43821"
MSIX_PUBLISHER_DISPLAY="bvv2001"
#MSIX_NAME_basic="FilterLab.Basic"
MSIX_NAME_basic="bvv2001.Ffmpegfiltersbench"
MSIX_NAME_extended="bvv2001.5347343F9761A"
MSIX_NAME_expert="FilterLab.Expert"
MSIX_NAME_expert_plus="FilterLab.ExpertPlus"
# Имя приложения в Store (Display name) — то же, что вы зарезервировали в Partner Center.
MSIX_DISPLAY_basic="Ffmpeg filters bench"
MSIX_DISPLAY_extended="Ffmpeg filters bench Extended"
MSIX_DISPLAY_expert="Ffmpeg filters bench Expert"
MSIX_DISPLAY_expert_plus="Ffmpeg filters bench Expert Plus"
MSIX_DESCRIPTION="A tool for selecting FFmpeg audio filters by ear."
