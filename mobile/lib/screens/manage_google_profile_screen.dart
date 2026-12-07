import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';

import '../api/api_client.dart';
import '../state/session.dart';
import 'ai_post/shared.dart';
import 'google_media_screen.dart';

const _blue = Color(0xFF2563EB);
const _days = ['MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY', 'SUNDAY'];
const _dayShort = {'MONDAY': 'Mon', 'TUESDAY': 'Tue', 'WEDNESDAY': 'Wed', 'THURSDAY': 'Thu', 'FRIDAY': 'Fri', 'SATURDAY': 'Sat', 'SUNDAY': 'Sun'};
const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/// Manage Google Profile (owner app, from the avatar menu): the business's Google listing — description, phone,
/// categories, opening date, hours, photos, posts, contact details and the AI settings — edited in place.
class ManageGoogleProfileScreen extends StatefulWidget {
  const ManageGoogleProfileScreen({super.key, required this.clientId});
  final int clientId;

  /// Opens "Open in Google" (overridable in tests).
  static Future<bool> Function(Uri url) openUrl = (url) => launchUrl(url, mode: LaunchMode.externalApplication);

  @override
  State<ManageGoogleProfileScreen> createState() => _ManageGoogleProfileScreenState();
}

class _ManageGoogleProfileScreenState extends State<ManageGoogleProfileScreen> {
  Map<String, dynamic>? _d;
  String? _error;
  String? _editing; // which row is open for editing
  String _photoTab = 'ADDITIONAL';
  String _postTab = 'STANDARD';

  ApiClient get _api => context.read<Session>().api;
  String get _base => '/api/clients/${widget.clientId}/google-profile';

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final d = await _api.get(_base) as Map<String, dynamic>;
      if (!mounted) return;
      setState(() {
        _d = d;
        _error = null;
        if (((d['post_counts'] as Map)[_postTab] as int? ?? 0) == 0) {
          final first = ['OFFER', 'STANDARD', 'EVENT'].where((t) => ((d['post_counts'] as Map)[t] as int? ?? 0) > 0);
          if (first.isNotEmpty) _postTab = first.first;
        }
      });
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    }
  }

  void _snack(String text, {bool error = false}) {
    final m = ScaffoldMessenger.of(context);
    m.hideCurrentSnackBar();
    m.showSnackBar(SnackBar(content: Text(text), backgroundColor: error ? Colors.red.shade700 : null));
  }

  /// Save some fields; the page shows what the server kept. Returns whether it worked.
  Future<bool> _save(Map<String, dynamic> changes) async {
    try {
      final d = await _api.patch(_base, changes) as Map<String, dynamic>;
      if (!mounted) return true;
      setState(() {
        _d = d;
        _editing = null;
      });
      final notes = (d['notes'] as List?)?.cast<String>() ?? const [];
      _snack(notes.isNotEmpty ? notes.first : (d['saved_on_google'] == true ? 'Saved — updated on Google' : 'Saved'));
      return true;
    } on ApiException catch (e) {
      if (mounted) _snack(e.message, error: true);
      return false;
    }
  }

  void _open(String key) => setState(() => _editing = _editing == key ? null : key);

  @override
  Widget build(BuildContext context) {
    final d = _d;
    return Scaffold(
      backgroundColor: const Color(0xFFF4F6F8),
      appBar: navyBar('Manage Google Profile', subtitle: context.read<Session>().me?.clientName),
      body: d == null
          ? Center(child: _error == null ? const CircularProgressIndicator() : Padding(padding: const EdgeInsets.all(24), child: Text(_error!, textAlign: TextAlign.center)))
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(key: const Key('gp-list'), padding: const EdgeInsets.fromLTRB(12, 12, 12, 30), children: [
                _header(d),
                _section('Business basics', [
                  _TextRow(
                      key: const Key('gp-phone'), icon: Icons.call_outlined, label: 'Primary phone', value: d['phone'] as String? ?? '',
                      help: 'This is the number customers call from your listing.', keyboard: TextInputType.phone,
                      open: _editing == 'phone', onOpen: () => _open('phone'), onSave: (v) => _save({'phone': v})),
                  _primaryCategory(d),
                  _additionalCategories(d),
                  _openingDate(d),
                ]),
                _hours(d),
                _photos(d),
                _posts(d),
                _section('Contact & address', [
                  _TextRow(
                      key: const Key('gp-website'), icon: Icons.language, label: 'Website', value: d['website'] as String? ?? '',
                      keyboard: TextInputType.url, open: _editing == 'website', onOpen: () => _open('website'), onSave: (v) => _save({'website': v})),
                  _TextRow(
                      key: const Key('gp-address'), icon: Icons.place_outlined, label: 'Address', value: d['address'] as String? ?? '',
                      lines: 3, help: d['live'] == true ? 'Saved here. Google verifies a new address, so change it on Google too.' : null,
                      open: _editing == 'address', onOpen: () => _open('address'), onSave: (v) => _save({'address': v})),
                  _TextRow(
                      key: const Key('gp-comm'), icon: Icons.chat_outlined, label: 'Communication Phone', value: d['communication_phone'] as String? ?? '',
                      note: 'All WhatsApp communication (new review / report / posts / activities) will be sent on this number',
                      keyboard: TextInputType.phone, open: _editing == 'comm', onOpen: () => _open('comm'),
                      onSave: (v) => _save({'communication_phone': v})),
                ]),
                _section('AI & automation', [
                  _TextRow(
                      key: const Key('gp-signoff'), icon: Icons.auto_awesome_outlined, label: 'AI Reply Salutation',
                      value: d['reply_sign_off'] as String? ?? '', placeholder: 'e.g. Dhanyavaad from our team',
                      note: 'These phrases will be used while replying to reviews', open: _editing == 'signoff', onOpen: () => _open('signoff'),
                      onSave: (v) => _save({'reply_sign_off': v})),
                  SwitchListTile(
                    key: const Key('gp-branding'),
                    contentPadding: EdgeInsets.zero,
                    title: const Text('Support Green Media Branding'),
                    subtitle: const Text('Small credit on your posters', style: TextStyle(fontSize: 12)),
                    value: d['branding'] == true,
                    onChanged: (v) => _save({'branding': v}),
                  ),
                ]),
              ]),
            ),
    );
  }

  // ---------- header ----------

  Widget _header(Map<String, dynamic> d) {
    final maps = d['maps_uri'] as String? ?? '';
    final logo = d['logo_url'] as String?;
    final name = d['name'] as String;
    final cat = (d['primary_category'] as Map?)?['name'] as String? ?? d['industry'] as String? ?? '';
    final photos = (d['photos'] as List).fold<int>(0, (n, t) => n + ((t as Map)['count'] as int));
    return _Card(children: [
      Stack(clipBehavior: Clip.none, children: [
        Container(
          height: 84,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(12),
            gradient: const LinearGradient(colors: [Color(0xFF16206B), Color(0xFF2E3A9A)]),
          ),
        ),
        Positioned(
          left: 12,
          bottom: -26,
          child: Container(
            width: 58,
            height: 58,
            decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(12), boxShadow: const [BoxShadow(color: Colors.black26, blurRadius: 4)]),
            clipBehavior: Clip.antiAlias,
            child: logo != null
                ? Image.network(logo, fit: BoxFit.cover, errorBuilder: (_, _, _) => _initials(name))
                : _initials(name),
          ),
        ),
      ]),
      const SizedBox(height: 32),
      Row(children: [
        Flexible(child: Text(name, key: const Key('gp-name'), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
        if (d['verified'] == true) const Padding(padding: EdgeInsets.only(left: 4), child: Icon(Icons.verified_outlined, size: 18, color: _blue)),
        const Spacer(),
        if (maps.isNotEmpty)
          TextButton(
            key: const Key('gp-open-google'),
            onPressed: () => ManageGoogleProfileScreen.openUrl(Uri.parse(maps)),
            child: const Text('Open in Google'),
          ),
      ]),
      Text([cat, d['city'] as String? ?? ''].where((x) => x.isNotEmpty).join(' · '), style: const TextStyle(color: Colors.black54, fontSize: 12)),
      const SizedBox(height: 8),
      Text((d['description'] as String? ?? '').isEmpty ? 'Add a description so customers know what you do.' : d['description'] as String,
          key: const Key('gp-description'), style: TextStyle(fontSize: 13, color: (d['description'] as String? ?? '').isEmpty ? Colors.black45 : null)),
      const SizedBox(height: 10),
      Wrap(spacing: 8, children: [
        OutlinedButton.icon(
          key: const Key('gp-rewrite'),
          style: OutlinedButton.styleFrom(foregroundColor: const Color(0xFFB04DE8), side: const BorderSide(color: Color(0xFFD9B8F3)), shape: const StadiumBorder()),
          onPressed: () => _editDescription(rewrite: true),
          icon: const Icon(Icons.auto_awesome, size: 16),
          label: const Text('Rewrite with AI'),
        ),
        TextButton(key: const Key('gp-edit-description'), onPressed: () => _editDescription(), child: const Text('Edit')),
      ]),
      if (photos == 0)
        Container(
          margin: const EdgeInsets.only(top: 10),
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
          decoration: BoxDecoration(color: const Color(0xFFFFF4E0), borderRadius: BorderRadius.circular(10)),
          child: const Row(children: [
            Icon(Icons.info_outline, size: 16, color: Color(0xFFB45309)),
            SizedBox(width: 8),
            Expanded(child: Text('No photos yet — listings with photos get more calls', style: TextStyle(fontSize: 12, color: Color(0xFF8A4B00)))),
          ]),
        ),
    ]);
  }

  Widget _initials(String name) => Container(
        color: const Color(0xFF2563EB),
        alignment: Alignment.center,
        child: Text(name.trim().split(RegExp(r'\s+')).take(2).map((w) => w.isEmpty ? '' : w[0].toUpperCase()).join(),
            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w700, fontSize: 18)),
      );

  Future<void> _editDescription({bool rewrite = false}) async {
    final d = _d!;
    final text = await showDialog<String>(
      context: context,
      builder: (_) => _DescriptionDialog(
        initial: d['description'] as String? ?? '',
        limit: (d['limits'] as Map)['description'] as int,
        rewrite: rewrite ? (String current) async => await _api.post('$_base/rewrite-description', {'text': current}) as Map<String, dynamic> : null,
      ),
    );
    if (text != null) await _save({'description': text});
  }

  // ---------- business basics ----------

  Widget _primaryCategory(Map<String, dynamic> d) {
    final cur = (d['primary_category'] as Map?)?['name'] as String? ?? '';
    return _Row(
      key: const Key('gp-primary'),
      icon: Icons.sell_outlined,
      label: 'Primary category',
      value: cur.isEmpty ? 'Not added' : cur,
      open: _editing == 'primary',
      onTap: () => _open('primary'),
      editor: _CategoryEditor(
        keyPrefix: 'primary',
        search: _searchCategories,
        initial: cur.isEmpty ? const [] : [Map<String, dynamic>.from(d['primary_category'] as Map)],
        single: true,
        help: 'One only — this is what Google matches searches against.',
        onCancel: () => _open('primary'),
        onSave: (list) => _save({'primary_category': list.first}),
      ),
    );
  }

  Widget _additionalCategories(Map<String, dynamic> d) {
    final cats = (d['additional_categories'] as List).cast<Map>().map((m) => Map<String, dynamic>.from(m)).toList();
    final max = (d['limits'] as Map)['additional_categories'] as int;
    return _Row(
      key: const Key('gp-additional'),
      icon: Icons.label_outline,
      label: 'Additional categories',
      value: cats.isEmpty ? 'Not added' : cats.map((c) => c['name']).join(' · '),
      open: _editing == 'additional',
      onTap: () => _open('additional'),
      editor: _CategoryEditor(
        keyPrefix: 'additional',
        search: _searchCategories,
        initial: cats,
        max: max,
        help: 'Up to $max more, for the other things you do. Your primary category is not affected.',
        onCancel: () => _open('additional'),
        onSave: (list) => _save({'additional_categories': list}),
      ),
    );
  }

  Future<List<Map<String, dynamic>>> _searchCategories(String q) async {
    final r = await _api.get('$_base/categories', {'q': q}) as Map<String, dynamic>;
    return (r['items'] as List).cast<Map>().map((m) => Map<String, dynamic>.from(m)).toList();
  }

  Widget _openingDate(Map<String, dynamic> d) {
    final v = d['opening_date'] as String? ?? '';
    String label() {
      final p = v.split('-');
      return '${_months[int.parse(p[1]) - 1]} ${p[0]}';
    }

    return _Row(
      key: const Key('gp-opening'),
      icon: Icons.event_outlined,
      label: 'Opening date',
      value: v.isEmpty ? 'Not added' : label(),
      valueColor: v.isEmpty ? const Color(0xFFE76F00) : null,
      action: v.isEmpty ? 'Add' : null,
      open: _editing == 'opening',
      onTap: () => _open('opening'),
      editor: _OpeningDateEditor(initial: v, onCancel: () => _open('opening'), onSave: (s) => _save({'opening_date': s})),
    );
  }

  // ---------- hours ----------

  Widget _hours(Map<String, dynamic> d) {
    final status = d['open_status'] as Map;
    final summary = (d['hours_summary'] as List).cast<Map>();
    final editing = _editing == 'hours';
    return _Card(children: [
      Row(children: [
        const Expanded(child: Text('Regular hours', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700))),
        TextButton(key: const Key('gp-hours-edit'), onPressed: () => _open('hours'), child: Text(editing ? 'Close' : (summary.isEmpty ? 'Add' : 'Edit'))),
      ]),
      if ((status['text'] as String).isNotEmpty)
        Container(
          key: const Key('gp-open-status'),
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(color: status['open'] == true ? const Color(0xFFE6F6EC) : const Color(0xFFFDECEC), borderRadius: BorderRadius.circular(8)),
          child: Row(children: [
            Icon(Icons.circle, size: 8, color: status['open'] == true ? green : red),
            const SizedBox(width: 6),
            Text(status['text'] as String, style: TextStyle(fontSize: 12, color: status['open'] == true ? green : red)),
          ]),
        ),
      if (summary.isEmpty && !editing) const Padding(padding: EdgeInsets.only(top: 6), child: Text('Not added', style: TextStyle(color: Colors.black45))),
      for (final s in summary)
        Padding(
          padding: const EdgeInsets.only(top: 8),
          child: Row(children: [
            Expanded(child: Text(s['days'] as String, style: const TextStyle(color: Colors.black54))),
            Text(s['hours'] as String),
          ]),
        ),
      if (editing)
        _HoursEditor(
          initial: Map<String, dynamic>.from(d['hours'] as Map),
          onCancel: () => _open('hours'),
          onSave: (h) => _save({'hours': h}),
        ),
    ]);
  }

  // ---------- photos ----------

  Widget _photos(Map<String, dynamic> d) {
    final tabs = (d['photos'] as List).cast<Map>();
    final tab = tabs.firstWhere((t) => t['key'] == _photoTab, orElse: () => tabs.first);
    final items = (tab['items'] as List).cast<Map>();
    return _Card(children: [
      const Text('Photos & videos', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
      const SizedBox(height: 10),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (final t in tabs)
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: ChoiceChip(
                key: Key('ph-tab-${t['key']}'),
                label: Text('${t['label']} ${t['count']}'),
                selected: t['key'] == _photoTab,
                onSelected: (_) => setState(() => _photoTab = t['key'] as String),
              ),
            ),
        ]),
      ),
      const SizedBox(height: 8),
      SizedBox(
        height: 72,
        child: items.isEmpty
            ? const Center(child: Text('No photos here yet', style: TextStyle(color: Colors.black45)))
            : ListView(scrollDirection: Axis.horizontal, children: [
                for (final m in items)
                  Padding(
                    padding: const EdgeInsets.only(right: 6),
                    child: ClipRRect(
                      borderRadius: BorderRadius.circular(8),
                      child: Stack(children: [
                        Image.network(m['url'] as String, width: 72, height: 72, fit: BoxFit.cover,
                            errorBuilder: (_, _, _) => Container(width: 72, height: 72, color: const Color(0xFFE5E9F0), child: const Icon(Icons.image_outlined))),
                        if (m['kind'] == 'video') const Positioned(right: 4, bottom: 4, child: Icon(Icons.play_circle, color: Colors.white, size: 20)),
                      ]),
                    ),
                  ),
              ]),
      ),
      const SizedBox(height: 6),
      Row(children: [
        Expanded(child: TextButton.icon(key: const Key('gp-add-photo'), onPressed: _addMedia, icon: const Icon(Icons.add_photo_alternate_outlined), label: const Text('Add photo'))),
        Expanded(child: TextButton.icon(key: const Key('gp-add-video'), onPressed: _addMedia, icon: const Icon(Icons.videocam_outlined), label: const Text('Add video'))),
      ]),
    ]);
  }

  Future<void> _addMedia() async {
    await Navigator.push(context, MaterialPageRoute<void>(builder: (_) => GoogleMediaScreen(clientId: widget.clientId)));
    if (mounted) _load();
  }

  // ---------- posts ----------

  Widget _posts(Map<String, dynamic> d) {
    final counts = d['post_counts'] as Map;
    final list = (d['posts'] as List).cast<Map>().where((p) => p['type'] == _postTab).toList();
    return _Card(children: [
      const Text('Posts on Google', style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
      const SizedBox(height: 10),
      SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (final t in const ['OFFER', 'ALERT', 'STANDARD', 'EVENT'])
            Padding(
              padding: const EdgeInsets.only(right: 6),
              child: ChoiceChip(
                key: Key('post-tab-$t'),
                label: Text('${t[0]}${t.substring(1).toLowerCase()}${(counts[t] as int? ?? 0) > 0 ? ' ${counts[t]}' : ''}'),
                selected: t == _postTab,
                onSelected: (_) => setState(() => _postTab = t),
              ),
            ),
        ]),
      ),
      if (_postTab == 'ALERT')
        const Padding(
          padding: EdgeInsets.symmetric(vertical: 10),
          child: Text('Google only shows alerts it announces itself. Use a Standard or Offer post for your news.',
              style: TextStyle(color: Colors.black54, fontSize: 12)),
        )
      else if (list.isEmpty)
        const Padding(padding: EdgeInsets.symmetric(vertical: 10), child: Text('No posts here yet', style: TextStyle(color: Colors.black45)))
      else
        for (final p in list) _postTile(p),
      Center(
        child: TextButton.icon(
          key: const Key('gp-add-post'),
          onPressed: _addPost,
          icon: const Icon(Icons.add),
          label: const Text('Add post'),
        ),
      ),
    ]);
  }

  Widget _postTile(Map p) {
    final title = (p['title'] as String? ?? '').isNotEmpty ? p['title'] as String : p['text'] as String;
    final date = DateTime.tryParse(p['date'] as String? ?? '')?.toLocal();
    final when = date == null ? '' : '${date.day} ${_months[date.month - 1]}';
    final state = p['posted'] == true
        ? 'Posted $when'
        : p['status'] == 'scheduled'
            ? 'Going out $when'
            : p['status'] == 'failed'
                ? 'Not posted'
                : 'Waiting for approval';
    return ListTile(
      key: Key('post-${p['id']}'),
      contentPadding: EdgeInsets.zero,
      leading: Container(
        width: 40,
        height: 40,
        decoration: BoxDecoration(color: const Color(0xFFEFF3FF), borderRadius: BorderRadius.circular(8)),
        child: Icon(p['type'] == 'OFFER' ? Icons.local_offer_outlined : p['type'] == 'EVENT' ? Icons.event : Icons.article_outlined, color: _blue),
      ),
      title: Text(title, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 14)),
      subtitle: Text(state, style: const TextStyle(fontSize: 12)),
      trailing: IconButton(key: Key('post-del-${p['id']}'), tooltip: 'Delete', icon: const Icon(Icons.delete_outline), onPressed: () => _deletePost(p)),
    );
  }

  Future<void> _deletePost(Map p) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Delete this post?'),
        content: Text(p['posted'] == true ? 'It will also be removed from your Google profile.' : 'It will not be posted.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          TextButton(key: const Key('post-del-confirm'), onPressed: () => Navigator.pop(c, true), child: const Text('Delete')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await _api.delete('$_base/posts/${p['id']}');
      if (!mounted) return;
      _snack('Post deleted');
      await _load();
    } on ApiException catch (e) {
      if (mounted) _snack(e.message, error: true);
    }
  }

  Future<void> _addPost() async {
    final created = await Navigator.push<Map<String, dynamic>>(
      context,
      MaterialPageRoute(builder: (_) => _AddPostScreen(base: _base, initialType: _postTab == 'ALERT' ? 'STANDARD' : _postTab)),
    );
    if (created == null || !mounted) return;
    setState(() => _postTab = created['type'] as String);
    _snack(created['status'] == 'scheduled' ? 'Post added — it goes out in a minute' : 'Post added — it waits for approval');
    await _load();
  }

  // ---------- pieces ----------

  Widget _section(String title, List<Widget> rows) => _Card(children: [
        Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
        const SizedBox(height: 4),
        ...rows,
      ]);
}

class _Card extends StatelessWidget {
  const _Card({required this.children});
  final List<Widget> children;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        // a Material (not a coloured box), so list rows and switches show their ink
        child: Material(
          color: Colors.white,
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: const BorderSide(color: Color(0xFFE3E8EF))),
          child: Padding(
            padding: const EdgeInsets.all(14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
          ),
        ),
      );
}

/// One row: icon, label and value; tapping opens [editor] under it.
class _Row extends StatelessWidget {
  const _Row({super.key, required this.icon, required this.label, required this.value, required this.open, required this.onTap, required this.editor,
      this.action, this.valueColor, this.note});
  final IconData icon;
  final String label, value;
  final String? action, note;
  final Color? valueColor;
  final bool open;
  final VoidCallback onTap;
  final Widget editor;

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        InkWell(
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 10),
            child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Icon(icon, size: 20, color: Colors.black54),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(label, style: const TextStyle(fontSize: 14)),
                  Text(value, maxLines: 2, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, color: valueColor ?? Colors.black54)),
                  if (note != null) Text(note!, style: const TextStyle(fontSize: 11, color: Colors.black45)),
                ]),
              ),
              if (action != null && !open)
                Text(action!, style: const TextStyle(color: _blue, fontWeight: FontWeight.w600))
              else
                Icon(open ? Icons.expand_less : Icons.chevron_right, color: Colors.black45),
            ]),
          ),
        ),
        if (open) Padding(padding: const EdgeInsets.only(left: 32, bottom: 10), child: editor),
      ]);
}

/// A text field row edited in place (phone, website, address, communication phone, salutation).
class _TextRow extends StatefulWidget {
  const _TextRow({super.key, required this.icon, required this.label, required this.value, required this.open, required this.onOpen,
      required this.onSave, this.help, this.note, this.placeholder, this.keyboard, this.lines = 1});
  final IconData icon;
  final String label, value;
  final String? help, note, placeholder;
  final TextInputType? keyboard;
  final int lines;
  final bool open;
  final VoidCallback onOpen;
  final Future<bool> Function(String) onSave;

  @override
  State<_TextRow> createState() => _TextRowState();
}

class _TextRowState extends State<_TextRow> {
  late final _c = TextEditingController(text: widget.value);
  bool _busy = false;

  @override
  void didUpdateWidget(_TextRow old) {
    super.didUpdateWidget(old);
    if (!widget.open && old.value != widget.value) _c.text = widget.value;
    if (widget.open && !old.open) _c.text = widget.value;
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    setState(() => _busy = true);
    await widget.onSave(_c.text.trim());
    if (mounted) setState(() => _busy = false);
  }

  @override
  Widget build(BuildContext context) => _Row(
        icon: widget.icon,
        label: widget.label,
        value: widget.value.isEmpty ? (widget.placeholder ?? 'Not added') : widget.value,
        note: widget.note,
        open: widget.open,
        onTap: widget.onOpen,
        editor: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          TextField(
            key: const Key('input'),
            controller: _c,
            autofocus: true,
            keyboardType: widget.keyboard,
            minLines: 1,
            maxLines: widget.lines,
            decoration: InputDecoration(isDense: true, hintText: widget.placeholder, border: OutlineInputBorder(borderRadius: BorderRadius.circular(10))),
          ),
          if (widget.help != null) Padding(padding: const EdgeInsets.only(top: 6), child: Text(widget.help!, style: const TextStyle(fontSize: 11, color: Colors.black45))),
          _Buttons(busy: _busy, onCancel: widget.onOpen, onSave: _save),
        ]),
      );
}

class _Buttons extends StatelessWidget {
  const _Buttons({required this.busy, required this.onCancel, required this.onSave, this.enabled = true});
  final bool busy, enabled;
  final VoidCallback onCancel;
  final VoidCallback onSave;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 8),
        child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
          TextButton(key: const Key('cancel'), onPressed: busy ? null : onCancel, child: const Text('Cancel')),
          const SizedBox(width: 8),
          FilledButton(
            key: const Key('save'),
            style: FilledButton.styleFrom(backgroundColor: _blue),
            onPressed: busy || !enabled ? null : onSave,
            child: busy ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white)) : const Text('Save'),
          ),
        ]),
      );
}

/// Pick categories: search (Google's list when connected) and chips; [single] for the primary category.
class _CategoryEditor extends StatefulWidget {
  const _CategoryEditor({required this.keyPrefix, required this.search, required this.initial, required this.help, required this.onCancel,
      required this.onSave, this.single = false, this.max = 1});
  final String keyPrefix, help;
  final Future<List<Map<String, dynamic>>> Function(String) search;
  final List<Map<String, dynamic>> initial;
  final bool single;
  final int max;
  final VoidCallback onCancel;
  final Future<bool> Function(List<Map<String, dynamic>>) onSave;

  @override
  State<_CategoryEditor> createState() => _CategoryEditorState();
}

class _CategoryEditorState extends State<_CategoryEditor> {
  late final List<Map<String, dynamic>> _picked = [...widget.initial];
  final _q = TextEditingController();
  List<Map<String, dynamic>> _hits = const [];
  Timer? _debounce;
  bool _busy = false;

  @override
  void dispose() {
    _debounce?.cancel();
    _q.dispose();
    super.dispose();
  }

  void _changed(String v) {
    _debounce?.cancel();
    if (v.trim().length < 2) {
      setState(() => _hits = const []);
      return;
    }
    _debounce = Timer(const Duration(milliseconds: 250), () async {
      try {
        final hits = await widget.search(v.trim());
        if (mounted && _q.text.trim() == v.trim()) setState(() => _hits = hits);
      } on ApiException {
        if (mounted) setState(() => _hits = const []);
      }
    });
  }

  void _pick(Map<String, dynamic> c) => setState(() {
        if (widget.single) {
          _picked
            ..clear()
            ..add(c);
        } else if (_picked.length < widget.max && !_picked.any((p) => (p['name'] as String).toLowerCase() == (c['name'] as String).toLowerCase())) {
          _picked.add(c);
        }
        _q.clear();
        _hits = const [];
      });

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (_picked.isNotEmpty)
          Wrap(spacing: 6, runSpacing: 6, children: [
            for (final c in _picked)
              InputChip(
                key: Key('chip-${c['name']}'),
                label: Text(c['name'] as String),
                onDeleted: () => setState(() => _picked.remove(c)),
              ),
          ]),
        const SizedBox(height: 6),
        if (widget.single || _picked.length < widget.max)
          TextField(
            key: Key('${widget.keyPrefix}-search'),
            controller: _q,
            decoration: InputDecoration(
              isDense: true,
              prefixIcon: const Icon(Icons.search, size: 18),
              hintText: widget.single ? 'Search a category' : '+ Add a category',
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(10)),
            ),
            onChanged: _changed,
          ),
        for (final h in _hits.take(6))
          ListTile(
            key: Key('cat-${h['name']}'),
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text(h['name'] as String),
            trailing: const Icon(Icons.add, size: 18),
            onTap: () => _pick(h),
          ),
        Padding(padding: const EdgeInsets.only(top: 6), child: Text(widget.help, style: const TextStyle(fontSize: 11, color: Colors.black45))),
        _Buttons(
          busy: _busy,
          enabled: !widget.single || _picked.isNotEmpty,
          onCancel: widget.onCancel,
          onSave: () async {
            setState(() => _busy = true);
            await widget.onSave(_picked);
            if (mounted) setState(() => _busy = false);
          },
        ),
      ]);
}

class _OpeningDateEditor extends StatefulWidget {
  const _OpeningDateEditor({required this.initial, required this.onCancel, required this.onSave});
  final String initial;
  final VoidCallback onCancel;
  final Future<bool> Function(String) onSave;

  @override
  State<_OpeningDateEditor> createState() => _OpeningDateEditorState();
}

class _OpeningDateEditorState extends State<_OpeningDateEditor> {
  int? _month, _year;
  bool _busy = false;

  @override
  void initState() {
    super.initState();
    if (widget.initial.isNotEmpty) {
      final p = widget.initial.split('-');
      _year = int.parse(p[0]);
      _month = int.parse(p[1]);
    }
  }

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final years = [for (var y = now.year; y >= 1950; y--) y];
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      const Text('Choose month and year', style: TextStyle(fontSize: 12, color: Colors.black54)),
      const SizedBox(height: 6),
      Row(children: [
        Expanded(
          child: DropdownButtonFormField<int>(
            key: const Key('open-month'),
            initialValue: _month,
            hint: const Text('Month'),
            decoration: const InputDecoration(isDense: true, border: OutlineInputBorder()),
            items: [for (var m = 1; m <= 12; m++) DropdownMenuItem(value: m, child: Text(_months[m - 1]))],
            onChanged: (v) => setState(() => _month = v),
          ),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: DropdownButtonFormField<int>(
            key: const Key('open-year'),
            initialValue: _year,
            hint: const Text('Year'),
            decoration: const InputDecoration(isDense: true, border: OutlineInputBorder()),
            items: [for (final y in years) DropdownMenuItem(value: y, child: Text('$y'))],
            onChanged: (v) => setState(() => _year = v),
          ),
        ),
      ]),
      _Buttons(
        busy: _busy,
        enabled: _month != null && _year != null,
        onCancel: widget.onCancel,
        onSave: () async {
          setState(() => _busy = true);
          await widget.onSave('$_year-${_month.toString().padLeft(2, '0')}');
          if (mounted) setState(() => _busy = false);
        },
      ),
    ]);
  }
}

/// Every day: Open (with times) / Closed / 24 h; "Apply to all days" copies Monday's hours.
class _HoursEditor extends StatefulWidget {
  const _HoursEditor({required this.initial, required this.onCancel, required this.onSave});
  final Map<String, dynamic> initial;
  final VoidCallback onCancel;
  final Future<bool> Function(Map<String, dynamic>) onSave;

  @override
  State<_HoursEditor> createState() => _HoursEditorState();
}

class _HoursEditorState extends State<_HoursEditor> {
  late final Map<String, Map<String, String>> _h = {
    for (final d in _days)
      d: {
        'state': (widget.initial[d] as Map?)?['state'] as String? ?? (widget.initial.isEmpty && d != 'SUNDAY' ? 'open' : 'closed'),
        'open': (widget.initial[d] as Map?)?['open'] as String? ?? '10:00',
        'close': (widget.initial[d] as Map?)?['close'] as String? ?? '19:00',
      },
  };
  bool _busy = false;
  static final _times = [for (var m = 0; m < 24 * 60; m += 30) '${(m ~/ 60).toString().padLeft(2, '0')}:${(m % 60).toString().padLeft(2, '0')}'];

  String _label(String hhmm) {
    final h = int.parse(hhmm.substring(0, 2)), m = hhmm.substring(3);
    return '${h % 12 == 0 ? 12 : h % 12}:$m ${h < 12 ? 'AM' : 'PM'}';
  }

  Widget _time(String day, String field) => DropdownButton<String>(
        key: Key('day-$day-$field'),
        value: _times.contains(_h[day]![field]) ? _h[day]![field] : null,
        isDense: true,
        isExpanded: true,
        items: [for (final t in _times) DropdownMenuItem(value: t, child: Text(_label(t)))],
        onChanged: (v) => setState(() => _h[day]![field] = v!),
      );

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        const SizedBox(height: 8),
        for (final d in _days)
          Padding(
            padding: const EdgeInsets.only(bottom: 10),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(children: [
                SizedBox(width: 40, child: Text(_dayShort[d]!, style: const TextStyle(fontWeight: FontWeight.w600))),
                Expanded(
                  child: SegmentedButton<String>(
                    key: Key('day-$d'),
                    showSelectedIcon: false,
                    style: const ButtonStyle(visualDensity: VisualDensity.compact),
                    segments: [
                      ButtonSegment(value: 'open', label: Text('Open', key: Key('day-$d-open'))),
                      ButtonSegment(value: 'closed', label: Text('Closed', key: Key('day-$d-closed'))),
                      ButtonSegment(value: '24h', label: Text('24 h', key: Key('day-$d-24h'))),
                    ],
                    selected: {_h[d]!['state']!},
                    onSelectionChanged: (v) => setState(() => _h[d]!['state'] = v.first),
                  ),
                ),
              ]),
              if (_h[d]!['state'] == 'open')
                Padding(
                  padding: const EdgeInsets.only(left: 40, top: 4),
                  child: Row(children: [
                    Expanded(child: _time(d, 'open')),
                    const Padding(padding: EdgeInsets.symmetric(horizontal: 8), child: Text('–')),
                    Expanded(child: _time(d, 'close')),
                  ]),
                ),
            ]),
          ),
        Row(children: [
          TextButton.icon(
            key: const Key('hours-apply-all'),
            onPressed: () => setState(() {
              for (final d in _days.skip(1)) {
                _h[d] = Map.of(_h['MONDAY']!);
              }
            }),
            icon: const Icon(Icons.copy_all_outlined, size: 18),
            label: const Text('Apply to all days'),
          ),
          const Spacer(),
        ]),
        _Buttons(
          busy: _busy,
          onCancel: widget.onCancel,
          onSave: () async {
            setState(() => _busy = true);
            await widget.onSave({
              for (final d in _days)
                d: _h[d]!['state'] == 'open' ? Map.of(_h[d]!) : {'state': _h[d]!['state']},
            });
            if (mounted) setState(() => _busy = false);
          },
        ),
      ]);
}

/// Edit or rewrite the description. [rewrite] (Rewrite with AI) fills in a suggestion first.
class _DescriptionDialog extends StatefulWidget {
  const _DescriptionDialog({required this.initial, required this.limit, this.rewrite});
  final String initial;
  final int limit;
  final Future<Map<String, dynamic>> Function(String current)? rewrite;

  @override
  State<_DescriptionDialog> createState() => _DescriptionDialogState();
}

class _DescriptionDialogState extends State<_DescriptionDialog> {
  late final _c = TextEditingController(text: widget.initial);
  bool _busy = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (widget.rewrite != null) _suggest();
  }

  Future<void> _suggest() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await widget.rewrite!(_c.text);
      if (mounted) _c.text = r['description'] as String;
    } on ApiException catch (e) {
      _error = e.message;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.rewrite != null ? 'Rewrite with AI' : 'Business description'),
        content: SizedBox(
          width: 420,
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (_busy) const LinearProgressIndicator(),
            TextField(
              key: const Key('description-input'),
              controller: _c,
              minLines: 4,
              maxLines: 8,
              maxLength: widget.limit,
              decoration: const InputDecoration(border: OutlineInputBorder(), hintText: 'What you do, who you serve and why customers visit'),
            ),
            if (_error != null) Text(_error!, style: const TextStyle(color: Colors.red, fontSize: 12)),
            if (widget.rewrite != null)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(onPressed: _busy ? null : _suggest, icon: const Icon(Icons.refresh, size: 16), label: const Text('Try again')),
              ),
          ]),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(
            key: const Key('description-save'),
            onPressed: _busy ? null : () => Navigator.pop(context, _c.text.trim()),
            child: const Text('Save'),
          ),
        ],
      );
}

/// Add a post: Standard, Offer (title, dates, coupon, terms) or Event (title, dates).
class _AddPostScreen extends StatefulWidget {
  const _AddPostScreen({required this.base, required this.initialType});
  final String base, initialType;

  @override
  State<_AddPostScreen> createState() => _AddPostScreenState();
}

class _AddPostScreenState extends State<_AddPostScreen> {
  late String _type = widget.initialType;
  final _title = TextEditingController(), _text = TextEditingController(), _coupon = TextEditingController(), _terms = TextEditingController();
  final _start = TextEditingController(), _end = TextEditingController();
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    for (final c in [_title, _text, _coupon, _terms, _start, _end]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _pickDate(TextEditingController c) async {
    final now = DateTime.now();
    final d = await showDatePicker(context: context, firstDate: now.subtract(const Duration(days: 1)), lastDate: now.add(const Duration(days: 365)),
        initialDate: DateTime.tryParse(c.text) ?? now);
    if (d != null) c.text = '${d.year}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';
  }

  Future<void> _submit() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final r = await context.read<Session>().api.post('${widget.base}/posts', {
        'type': _type, 'text': _text.text.trim(), 'title': _title.text.trim(), 'start': _start.text.trim(), 'end': _end.text.trim(),
        'coupon': _coupon.text.trim(), 'terms': _terms.text.trim(),
      }) as Map<String, dynamic>;
      if (mounted) Navigator.pop(context, r);
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Widget _field(TextEditingController c, String label, String key, {int lines = 1, int? max, String? hint, VoidCallback? pick}) => Padding(
        padding: const EdgeInsets.only(bottom: 12),
        child: TextField(
          key: Key(key),
          controller: c,
          minLines: lines,
          maxLines: lines,
          maxLength: max,
          decoration: InputDecoration(
            labelText: label,
            hintText: hint,
            border: const OutlineInputBorder(),
            suffixIcon: pick == null ? null : IconButton(icon: const Icon(Icons.calendar_today_outlined, size: 18), onPressed: pick),
          ),
        ),
      );

  @override
  Widget build(BuildContext context) {
    final dated = _type != 'STANDARD';
    return Scaffold(
      appBar: navyBar('Add post'),
      body: ListView(padding: const EdgeInsets.all(16), children: [
        SegmentedButton<String>(
          key: const Key('post-type'),
          segments: const [
            ButtonSegment(value: 'STANDARD', label: Text('Standard', key: Key('post-type-STANDARD'))),
            ButtonSegment(value: 'OFFER', label: Text('Offer', key: Key('post-type-OFFER'))),
            ButtonSegment(value: 'EVENT', label: Text('Event', key: Key('post-type-EVENT'))),
          ],
          selected: {_type},
          onSelectionChanged: (v) => setState(() => _type = v.first),
        ),
        const SizedBox(height: 16),
        if (dated) _field(_title, _type == 'OFFER' ? 'Offer title' : 'Event title', 'post-title', max: 58),
        _field(_text, 'What do you want to tell customers?', 'post-text', lines: 4, max: 1500),
        if (dated)
          Row(children: [
            Expanded(child: _field(_start, 'Starts', 'post-start', hint: 'YYYY-MM-DD', pick: () => _pickDate(_start))),
            const SizedBox(width: 10),
            Expanded(child: _field(_end, 'Ends', 'post-end', hint: 'YYYY-MM-DD', pick: () => _pickDate(_end))),
          ]),
        if (_type == 'OFFER') ...[
          _field(_coupon, 'Coupon code (optional)', 'post-coupon', max: 58),
          _field(_terms, 'Terms (optional)', 'post-terms', lines: 2, max: 500),
        ],
        if (_error != null) Padding(padding: const EdgeInsets.only(bottom: 8), child: Text(_error!, style: const TextStyle(color: Colors.red))),
        GradientButton(key: const Key('post-submit'), label: _busy ? 'Adding…' : 'Add post', onPressed: _busy ? null : _submit),
      ]),
    );
  }
}
