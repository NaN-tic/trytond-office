from trytond.pool import Pool

from . import action
from . import ai
from . import attachment
from . import chat
from . import document
from . import export
from . import version


def register():
    Pool.register(
        action.View,
        action.Action,
        action.ActionDocument,
        action.Menu,
        ai.AIConfiguration,
        attachment.Index,
        attachment.ModelAccess,
        attachment.RuleGroup,
        attachment.Category,
        attachment.Unlinked,
        attachment.Attachment,
        attachment.AttachmentReaderGroup,
        attachment.AttachmentWriterGroup,
        attachment.AttachmentCategory,
        attachment.AttachmentCategoryUnion,
        attachment.CategoryReadOnlyGroup,
        attachment.CategoryReadWriteGroup,
        attachment.CategoryReadOnlyUser,
        attachment.CategoryReadWriteUser,
        chat.Chat,
        chat.ChatUser,
        chat.Rule,
        chat.Channel,
        document.DocumentStyle,
        document.Configuration,
        document.DocumentTemplate,
        document.DocumentCreateStart,
        export.AttachmentExportStart,
        version.DocumentVersion,
        version.DocumentHistoryStart,
        module='office', type_='model')
    Pool.register(
        export.AttachmentPDF,
        export.AttachmentMicrosoftOffice,
        export.AttachmentOpenDocument,
        export.AttachmentCustom,
        module='office', type_='report')
    Pool.register(
        attachment.AttachmentCategoryOpen,
        export.AttachmentExport,
        version.DocumentHistory,
        document.DocumentCreate,
        module='office', type_='wizard')
