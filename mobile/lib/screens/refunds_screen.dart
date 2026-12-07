import 'package:intl/intl.dart';
import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import '../api/api_client.dart';
import '../state/session.dart';
import 'ai_post/shared.dart';
import 'my_plan_screen.dart' show rupees;

/// Refunds (staff): the owners' refund requests. "Complete refund" sends the money back through Razorpay (a practice
/// payment is only recorded), cancels the plan and emails the owner; "Reject" closes the request with a note.
class RefundsScreen extends StatefulWidget {
  const RefundsScreen({super.key});

  @override
  State<RefundsScreen> createState() => _RefundsScreenState();
}

class _RefundsScreenState extends State<RefundsScreen> {
  static const _tabs = [('open', 'Waiting'), ('refunded', 'Refunded'), ('rejected', 'Rejected')];
  String _status = 'open';
  Map<String, dynamic>? _d;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await context.read<Session>().api.get('/api/refund-requests', {'status': _status}) as Map<String, dynamic>;
      if (mounted) {
        setState(() {
          _d = d;
          _error = null;
        });
      }
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  void _toast(String text, {bool ok = true}) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text), backgroundColor: ok ? green : Colors.red.shade700));

  Future<void> _complete(Map<String, dynamic> r) async {
    final body = await showDialog<Map<String, dynamic>>(context: context, builder: (_) => _CompleteDialog(r: r));
    if (body == null || !mounted) return;
    try {
      final out = await context.read<Session>().api.post('/api/refund-requests/${r['id']}/complete', body) as Map<String, dynamic>;
      if (!mounted) return;
      _toast('Refunded ${rupees(out['refund_amount'] as num)} to ${out['company_name']} · plan cancelled');
      _load();
    } on ApiException catch (e) {
      if (mounted) _toast(e.message, ok: false);
    }
  }

  Future<void> _reject(Map<String, dynamic> r) async {
    final note = await showDialog<String>(context: context, builder: (_) => const _RejectDialog());
    if (note == null || !mounted) return;
    try {
      await context.read<Session>().api.post('/api/refund-requests/${r['id']}/reject', {'note': note});
      if (!mounted) return;
      _toast('Refund request rejected');
      _load();
    } on ApiException catch (e) {
      if (mounted) _toast(e.message, ok: false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final d = _d;
    final counts = (d?['counts'] as Map?) ?? const {};
    return Scaffold(
      appBar: AppBar(title: const Text('Refunds')),
      body: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(12, 8, 12, 4),
          child: Wrap(spacing: 8, children: [
            for (final (k, label) in _tabs)
              ChoiceChip(
                key: Key('refunds-tab-$k'),
                label: Text('$label (${counts[k] ?? 0})'),
                selected: _status == k,
                onSelected: (_) {
                  setState(() {
                    _status = k;
                    _d = null;
                  });
                  _load();
                },
              ),
          ]),
        ),
        Expanded(
          child: _error != null
              ? Center(child: Padding(padding: const EdgeInsets.all(24), child: Text(_error!, textAlign: TextAlign.center)))
              : d == null
                  ? const Center(child: CircularProgressIndicator())
                  : RefreshIndicator(
                      onRefresh: _load,
                      child: (d['requests'] as List).isEmpty
                          ? ListView(children: const [
                              Padding(
                                padding: EdgeInsets.all(32),
                                child: Text('No refund requests here.\nOwners ask from the app: Settings → Refund Request.',
                                    textAlign: TextAlign.center, style: TextStyle(color: Colors.black54)),
                              ),
                            ])
                          : ListView(
                              padding: const EdgeInsets.fromLTRB(12, 4, 12, 24),
                              children: [
                                for (final r in (d['requests'] as List).cast<Map<String, dynamic>>())
                                  _RequestTile(
                                    r: r,
                                    canHandle: d['can_handle'] == true,
                                    onComplete: () => _complete(r),
                                    onReject: () => _reject(r),
                                  ),
                              ],
                            ),
                    ),
        ),
      ]),
    );
  }
}

class _RequestTile extends StatelessWidget {
  const _RequestTile({required this.r, required this.canHandle, required this.onComplete, required this.onReject});
  final Map<String, dynamic> r;
  final bool canHandle;
  final VoidCallback onComplete, onReject;

  @override
  Widget build(BuildContext context) {
    final pay = r['payment'] as Map<String, dynamic>;
    final day = DateFormat('d MMM yyyy');
    final status = r['status'] as String;
    final (fg, label) = switch (status) {
      'refunded' => (green, 'Refunded ${rupees(r['refund_amount'] as num)}'),
      'rejected' => (red, 'Rejected'),
      _ => (const Color(0xFFE08A1E), 'Waiting'),
    };
    final paidAt = pay['paid_at'] as String?;
    return Card(
      key: Key('refund-${r['id']}'),
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Expanded(child: Text(r['company_name'] as String, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700))),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              decoration: BoxDecoration(color: fg.withValues(alpha: .12), borderRadius: BorderRadius.circular(20)),
              child: Text(label, style: TextStyle(color: fg, fontWeight: FontWeight.w600, fontSize: 12)),
            ),
          ]),
          const SizedBox(height: 6),
          Text('${pay['plan_name']} · ${rupees(pay['amount'] as num)}'
              '${pay['demo'] == true ? ' · practice' : pay['test'] == true ? ' · test' : ''}'),
          Text(
            [
              if (paidAt != null) 'Paid ${day.format(DateTime.parse(paidAt).toLocal())}',
              'asked ${day.format(DateTime.parse(r['created_at'] as String).toLocal())}',
              if ((pay['payment_ref'] as String? ?? '').isNotEmpty) pay['payment_ref'] as String,
            ].join(' · '),
            style: const TextStyle(color: Colors.black54, fontSize: 12),
          ),
          if ((r['reason'] as String).isNotEmpty) ...[
            const SizedBox(height: 6),
            Text('“${r['reason']}”', style: const TextStyle(fontStyle: FontStyle.italic)),
          ],
          if (status != 'open') ...[
            const SizedBox(height: 6),
            Text(
              [
                if (r['handled_at'] != null) day.format(DateTime.parse(r['handled_at'] as String).toLocal()),
                if ((r['handled_by'] as String? ?? '').isNotEmpty) r['handled_by'] as String,
                if ((pay['refund_ref'] as String? ?? '').isNotEmpty) pay['refund_ref'] as String,
                if ((pay['refund_status'] as String? ?? '').isNotEmpty && pay['demo'] != true) pay['refund_status'] as String,
              ].join(' · '),
              style: const TextStyle(color: Colors.black54, fontSize: 12),
            ),
            if ((r['note'] as String? ?? '').isNotEmpty) Text('Note: ${r['note']}', style: const TextStyle(fontSize: 12)),
          ],
          if (status == 'open' && canHandle) ...[
            const SizedBox(height: 10),
            Row(children: [
              Expanded(
                child: FilledButton.icon(
                  key: Key('refund-complete-${r['id']}'),
                  style: FilledButton.styleFrom(backgroundColor: green),
                  onPressed: onComplete,
                  icon: const Icon(Icons.currency_rupee, size: 18),
                  label: const Text('Complete refund'),
                ),
              ),
              const SizedBox(width: 8),
              OutlinedButton(key: Key('refund-reject-${r['id']}'), onPressed: onReject, child: const Text('Reject')),
            ]),
          ],
        ]),
      ),
    );
  }
}

/// Amount (filled in with what was paid less the gateway charge) and a note for the owner; confirms before refunding.
class _CompleteDialog extends StatefulWidget {
  const _CompleteDialog({required this.r});
  final Map<String, dynamic> r;

  @override
  State<_CompleteDialog> createState() => _CompleteDialogState();
}

class _CompleteDialogState extends State<_CompleteDialog> {
  late final _amount = TextEditingController(text: _rupeesText(widget.r['suggested_amount'] as int));
  final _note = TextEditingController();
  String? _error;

  static String _rupeesText(int paise) => paise % 100 == 0 ? '${paise ~/ 100}' : (paise / 100).toStringAsFixed(2);

  @override
  void dispose() {
    _amount.dispose();
    _note.dispose();
    super.dispose();
  }

  void _submit() {
    final paid = (widget.r['payment'] as Map)['amount'] as int;
    final value = double.tryParse(_amount.text.replaceAll(',', '').replaceAll('₹', '').trim());
    final paise = value == null ? null : (value * 100).round();
    if (paise == null || paise < 100 || paise > paid) {
      setState(() => _error = 'Enter an amount between ₹1 and ${rupees(paid)}');
      return;
    }
    Navigator.pop(context, {'amount': paise, 'note': _note.text.trim()});
  }

  @override
  Widget build(BuildContext context) {
    final r = widget.r;
    final pay = r['payment'] as Map<String, dynamic>;
    return AlertDialog(
      title: const Text('Complete refund'),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('${r['company_name']} · ${pay['plan_name']}'),
          Text('Paid ${rupees(pay['amount'] as num)} · ${r['gateway_fee_pct']}% gateway charge deducted',
              style: const TextStyle(color: Colors.black54, fontSize: 12)),
          const SizedBox(height: 12),
          TextField(
            key: const Key('refund-amount'),
            controller: _amount,
            keyboardType: const TextInputType.numberWithOptions(decimal: true),
            decoration: InputDecoration(labelText: 'Refund amount (₹)', prefixText: '₹ ', errorText: _error, border: const OutlineInputBorder()),
          ),
          const SizedBox(height: 10),
          TextField(
            key: const Key('refund-note'),
            controller: _note,
            maxLines: 2,
            maxLength: 1000,
            decoration: const InputDecoration(labelText: 'Note to the owner (optional)', border: OutlineInputBorder()),
          ),
          Text(
            pay['demo'] == true
                ? 'Practice payment: the refund is recorded, no money moves.'
                : 'Razorpay sends the money back to the owner’s account in 5–7 business days.',
            style: const TextStyle(fontSize: 12, color: Colors.black54),
          ),
          const SizedBox(height: 4),
          const Text('Their plan is cancelled and they get an email.', style: TextStyle(fontSize: 12, color: Colors.black54)),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(key: const Key('refund-confirm'), style: FilledButton.styleFrom(backgroundColor: green), onPressed: _submit,
            child: const Text('Refund & cancel plan')),
      ],
    );
  }
}

class _RejectDialog extends StatefulWidget {
  const _RejectDialog();

  @override
  State<_RejectDialog> createState() => _RejectDialogState();
}

class _RejectDialogState extends State<_RejectDialog> {
  final _note = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Reject refund request'),
        content: TextField(
          key: const Key('reject-note'),
          controller: _note,
          maxLines: 3,
          decoration: InputDecoration(labelText: 'Why? (sent to the owner)', errorText: _error, border: const OutlineInputBorder()),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(
            key: const Key('reject-confirm'),
            style: FilledButton.styleFrom(backgroundColor: red),
            onPressed: () => _note.text.trim().length < 3 ? setState(() => _error = 'Tell the owner why') : Navigator.pop(context, _note.text.trim()),
            child: const Text('Reject'),
          ),
        ],
      );
}
