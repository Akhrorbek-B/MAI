import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../core/network/api_exception.dart';
import '../../core/theme/app_colors.dart';
import '../../core/widgets/app_widgets.dart';
import 'extras_repository.dart';

/// Shikoyat sabablari (server bilan bir xil kalitlar)
const _aiReasons = [
  ('offensive', 'Haqoratli yoki nomaqbul', Icons.report_outlined),
  ('wrong', "Noto'g'ri yoki chalg'ituvchi", Icons.rule_rounded),
  ('harmful', 'Xavfli yoki zararli', Icons.dangerous_outlined),
  ('other', 'Boshqa', Icons.more_horiz_rounded),
];

const _chatReasons = [
  ('offensive', 'Haqorat yoki nomaqbul gap', Icons.report_outlined),
  ('harmful', "Tahdid yoki xavfli taklif", Icons.dangerous_outlined),
  ('spam', 'Spam yoki bezovta qilish', Icons.do_not_disturb_on_outlined),
  ('other', 'Boshqa', Icons.more_horiz_rounded),
];

/// AI javobidan shikoyat (Google Play talabi: AI kontentini ilova ichidan belgilash imkoni).
/// [source]: 'assistant' | 'explain'
Future<void> reportAiContent(BuildContext context, {required String source, required String content}) =>
    _show(context, title: 'AI javobidan shikoyat', reasons: _aiReasons, kind: 'ai', source: source, content: content);

/// Chatdagi xabar ([messageId]) yoki umuman suhbatdosh ustidan shikoyat
Future<void> reportChat(BuildContext context, {required String conversationId, String? messageId}) => _show(
      context,
      title: messageId == null ? 'Foydalanuvchi ustidan shikoyat' : 'Xabar ustidan shikoyat',
      reasons: _chatReasons,
      kind: 'chat',
      conversationId: conversationId,
      messageId: messageId,
    );

Future<void> _show(
  BuildContext context, {
  required String title,
  required List<(String, String, IconData)> reasons,
  required String kind,
  String? source,
  String? content,
  String? conversationId,
  String? messageId,
}) async {
  final sent = await showModalBottomSheet<bool>(
    context: context,
    useRootNavigator: true,
    isScrollControlled: true,
    showDragHandle: true,
    builder: (_) => _ReportSheet(
      title: title,
      reasons: reasons,
      kind: kind,
      source: source,
      content: content,
      conversationId: conversationId,
      messageId: messageId,
    ),
  );
  if (sent == true && context.mounted) {
    showSnack(context, "Rahmat! Shikoyatingiz yuborildi — jamoamiz ko'rib chiqadi");
  }
}

class _ReportSheet extends ConsumerStatefulWidget {
  const _ReportSheet({
    required this.title,
    required this.reasons,
    required this.kind,
    this.source,
    this.content,
    this.conversationId,
    this.messageId,
  });

  final String title;
  final List<(String, String, IconData)> reasons;
  final String kind;
  final String? source;
  final String? content;
  final String? conversationId;
  final String? messageId;

  @override
  ConsumerState<_ReportSheet> createState() => _ReportSheetState();
}

class _ReportSheetState extends ConsumerState<_ReportSheet> {
  final _comment = TextEditingController();
  String? _reason;
  bool _sending = false;
  String? _error;

  @override
  void dispose() {
    _comment.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final reason = _reason;
    if (reason == null || _sending) return;
    setState(() {
      _sending = true;
      _error = null;
    });
    try {
      await ref.read(extrasRepositoryProvider).sendReport(
            kind: widget.kind,
            reason: reason,
            comment: _comment.text,
            source: widget.source,
            content: widget.content,
            conversationId: widget.conversationId,
            messageId: widget.messageId,
          );
      if (mounted) Navigator.of(context).pop(true);
    } on Object catch (e) {
      if (mounted) {
        setState(() {
          _sending = false;
          _error = errorText(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: EdgeInsets.fromLTRB(20, 0, 20, 20 + MediaQuery.viewInsetsOf(context).bottom),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Text(widget.title, style: context.text.titleLarge),
            const SizedBox(height: 4),
            Text(
              'Sababini tanlang. Shikoyat jamoamizga boradi, suhbatdoshingizga bildirilmaydi.',
              style: context.text.bodyMedium?.copyWith(color: context.colors.onSurfaceVariant),
            ),
            const SizedBox(height: 12),
            for (final (key, label, icon) in widget.reasons)
              ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 8),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
                selected: _reason == key,
                selectedTileColor: context.colors.primary.withValues(alpha: 0.08),
                leading: Icon(icon),
                title: Text(label),
                trailing: _reason == key ? Icon(Icons.check_circle_rounded, color: context.colors.primary) : null,
                onTap: _sending
                    ? null
                    : () {
                        HapticFeedback.selectionClick();
                        setState(() => _reason = key);
                      },
              ),
            const SizedBox(height: 10),
            TextField(
              controller: _comment,
              enabled: !_sending,
              minLines: 1,
              maxLines: 4,
              maxLength: 1000,
              textCapitalization: TextCapitalization.sentences,
              decoration: const InputDecoration(labelText: 'Izoh (ixtiyoriy)', counterText: ''),
            ),
            if (_error != null) ...[
              const SizedBox(height: 10),
              Text(_error!, style: TextStyle(color: context.appColors.danger)),
            ],
            const SizedBox(height: 16),
            PrimaryButton(
              label: 'Yuborish',
              icon: Icons.flag_rounded,
              loading: _sending,
              onPressed: _reason == null ? null : _send,
            ),
          ],
        ),
      ),
    );
  }
}
