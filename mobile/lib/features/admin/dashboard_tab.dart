import 'package:flutter/material.dart';

import '../../core/api.dart';
import '../../shared/ui.dart';

const _ink = Color(0xFF172B4D);
const _blue = Color(0xFF356AE6);
const _green = Color(0xFF169B72);
const _muted = Color(0xFF718096);

class DashboardTab extends StatefulWidget {
  const DashboardTab({super.key});
  @override
  State<DashboardTab> createState() => _DashboardTabState();
}

class _DashboardTabState extends State<DashboardTab> with LivePolling<DashboardTab> {
  Map<String, dynamic> data = {};
  List<Map<String, dynamic>> timers = [];
  List<Map<String, dynamic>> activities = [];
  List<Map<String, dynamic>> weekly = [];
  DateTime fetchedAt = DateTime.now();
  String? error;
  bool loaded = false;

  @override
  void initState() { super.initState(); startPolling(); }

  @override
  Future<void> refresh() async {
    try {
      final r = asMap(await Api.instance.get('/api/reports/dashboard/'));
      if (!mounted) return;
      setState(() {
        data = r;
        timers = asMapList(r['active_timer_list']);
        activities = asMapList(r['recent_activities']);
        weekly = asMapList(r['weekly_attendance']);
        fetchedAt = DateTime.now(); error = null; loaded = true;
      });
    } on ApiException catch (e) { if (mounted) setState(() => error = e.message); }
  }

  @override
  Widget build(BuildContext context) {
    if (!loaded && error == null) return const Center(child: CircularProgressIndicator());
    final tasks = asMap(data['tasks']);
    final proj = asMap(data['projects']);
    final now = DateTime.now();
    final greeting = now.hour < 12 ? 'Good morning' : now.hour < 17 ? 'Good afternoon' : 'Good evening';
    final date = '${_months[now.month - 1]} ${now.day}, ${now.year}';
    final cards = <_Kpi>[
      _Kpi('Active Projects', '${proj['in_progress'] ?? 0}', Icons.folder_open_outlined, const Color(0xFF7257C8)),
      _Kpi('Pending Tasks', '${(tasks['todo'] ?? 0) + (tasks['in_review'] ?? 0)}', Icons.pending_actions_outlined, const Color(0xFFB7791F)),
      _Kpi('Completed Tasks', '${tasks['completed'] ?? 0}', Icons.task_alt_outlined, _green),
    ];
    final width = MediaQuery.sizeOf(context).width;
    final cols = width >= 1180 ? 3 : width >= 700 ? 3 : 2;
    return RefreshIndicator(
      onRefresh: refresh,
      child: ListView(padding: const EdgeInsets.fromLTRB(20, 18, 20, 28), children: [
        if (error != null) ErrorBanner(error!),
        Row(children: [
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('$greeting, ${data['display_name'] ?? 'Admin'}', style: const TextStyle(fontSize: 23, fontWeight: FontWeight.w800, color: _ink)),
            const SizedBox(height: 4), Text(date, style: const TextStyle(color: _muted, fontSize: 13)),
          ])),
          Container(padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 8), decoration: BoxDecoration(color: const Color(0xFFEAF1FF), borderRadius: BorderRadius.circular(20)), child: Row(children: [const Icon(Icons.circle, color: _green, size: 8), const SizedBox(width: 7), Text('Live data', style: TextStyle(color: _blue, fontWeight: FontWeight.w600, fontSize: 12))])),
        ]),
        const SizedBox(height: 20),
        GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          itemCount: cards.length,
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: cols,
            crossAxisSpacing: 12,
            mainAxisSpacing: 12,
            // Fixed card height; grows with the phone's font-size setting (max 1.4x)
            mainAxisExtent: 124 * MediaQuery.textScalerOf(context).scale(1).clamp(1.0, 1.4).toDouble(),
          ),
          itemBuilder: (context, i) => _KpiCard(item: cards[i]),
        ),
        const SizedBox(height: 20),

        // Weekly Attendance (hidden)
        // LayoutBuilder(builder: (context, c) {
        //   final wide = c.maxWidth > 760;
        //   final attendance = _Panel(title: 'Weekly Attendance', subtitle: 'Employees checked in each day', child: SizedBox(height: 205, child: _WeeklyChart(rows: weekly)));
        //   final status = _Panel(title: 'Task Status', subtitle: 'Current task distribution', child: SizedBox(height: 205, child: _TaskDonut(tasks: tasks)));
        //   if (wide) return Row(crossAxisAlignment: CrossAxisAlignment.start, children: [Expanded(child: attendance), const SizedBox(width: 14), Expanded(child: status)]);
        //   return Column(children: [attendance, const SizedBox(height: 14), status]);
        // }),

        // Task Status (kept)
        _Panel(
          title: 'Task Status',
          subtitle: 'Current task distribution',
          child: SizedBox(height: 205, child: _TaskDonut(tasks: tasks)),
        ),

        // Who's Working Now (hidden)
        // const SizedBox(height: 20),
        // _Panel(title: "Who's Working Now", subtitle: 'Active employee timers', child: timers.isEmpty ? const _EmptyLine(text: 'No active timers right now') : Column(children: [for (var i = 0; i < timers.length; i++) _WorkingRow(item: timers[i], fetchedAt: fetchedAt, last: i == timers.length - 1)])),

        // Recent Activities (hidden)
        // const SizedBox(height: 14),
        // _Panel(title: 'Recent Activities', subtitle: 'Latest updates across your workspace', child: activities.isEmpty ? const _EmptyLine(text: 'No recent activity available') : Column(children: [for (var i = 0; i < activities.length && i < 5; i++) _ActivityRow(item: activities[i], last: i == activities.length - 1 || i == 4)])),
      ]),
    );
  }
}

class _Kpi { final String label, value; final IconData icon; final Color color; const _Kpi(this.label,this.value,this.icon,this.color); }
class _KpiCard extends StatelessWidget { final _Kpi item; const _KpiCard({required this.item}); @override Widget build(BuildContext context) => Container(padding: const EdgeInsets.all(15), decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(15), border: Border.all(color: const Color(0xFFE8EDF4)), boxShadow: const [BoxShadow(color: Color(0x080B1F44), blurRadius: 12, offset: Offset(0, 3))]), child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [Container(width: 34,height: 34,decoration: BoxDecoration(color:item.color.withValues(alpha:.10),borderRadius:BorderRadius.circular(10)),child:Icon(item.icon,color:item.color,size:19)), FittedBox(fit:BoxFit.scaleDown,alignment:Alignment.centerLeft,child:Text(item.value,style:const TextStyle(fontSize:25,fontWeight:FontWeight.w800,color:_ink))), Text(item.label,style:const TextStyle(fontSize:12,color:_muted,fontWeight:FontWeight.w600),maxLines:1,overflow:TextOverflow.ellipsis)])); }
class _Panel extends StatelessWidget { final String title,subtitle; final Widget child; const _Panel({required this.title,required this.subtitle,required this.child}); @override Widget build(BuildContext context)=>Container(width:double.infinity,padding:const EdgeInsets.all(17),decoration:BoxDecoration(color:Colors.white,borderRadius:BorderRadius.circular(16),border:Border.all(color:const Color(0xFFE8EDF4)),boxShadow:const [BoxShadow(color:Color(0x070B1F44),blurRadius:12,offset:Offset(0,3))]),child:Column(crossAxisAlignment:CrossAxisAlignment.start,children:[Text(title,style:const TextStyle(fontSize:16,fontWeight:FontWeight.w800,color:_ink)),const SizedBox(height:3),Text(subtitle,style:const TextStyle(fontSize:12,color:_muted)),const SizedBox(height:15),child])); }
class _EmptyLine extends StatelessWidget { final String text; const _EmptyLine({required this.text}); @override Widget build(BuildContext context)=>Padding(padding:const EdgeInsets.symmetric(vertical:30),child:Center(child:Text(text,style:const TextStyle(color:_muted,fontSize:13)))); }
class _WorkingRow extends StatelessWidget { final Map<String,dynamic> item; final DateTime fetchedAt; final bool last; const _WorkingRow({required this.item,required this.fetchedAt,required this.last}); @override Widget build(BuildContext context)=>Column(children:[ListTile(contentPadding:EdgeInsets.zero,dense:true,leading:CircleAvatar(radius:18,backgroundColor:const Color(0xFFEAF1FF),child:Text((item['username']??'?').toString().characters.first.toUpperCase(),style:const TextStyle(color:_blue,fontWeight:FontWeight.bold))),title:Text('${item['username']??'Employee'}',style:const TextStyle(fontWeight:FontWeight.w700,color:_ink,fontSize:13)),subtitle:Text(item['task_title']?.toString()??'Working on task',style:const TextStyle(color:_muted,fontSize:12)),trailing:Text(_duration((item['elapsed_seconds']??0) as int),style:const TextStyle(fontWeight:FontWeight.w700,color:_green,fontSize:12))),if(!last)const Divider(height:1)]); }
class _ActivityRow extends StatelessWidget { final Map<String,dynamic> item; final bool last; const _ActivityRow({required this.item,required this.last}); @override Widget build(BuildContext context)=>Column(children:[ListTile(contentPadding:EdgeInsets.zero,dense:true,leading:Container(width:34,height:34,decoration:BoxDecoration(color:const Color(0xFFF0F4FA),borderRadius:BorderRadius.circular(10)),child:const Icon(Icons.bolt_outlined,color:_blue,size:18)),title:Text(item['message']?.toString()??'Workspace activity',style:const TextStyle(fontSize:13,fontWeight:FontWeight.w600,color:_ink)),subtitle:Text(item['timestamp']?.toString()??'',style:const TextStyle(fontSize:11,color:_muted))),if(!last)const Divider(height:1)]); }
class _WeeklyChart extends StatelessWidget { final List<Map<String,dynamic>> rows; const _WeeklyChart({required this.rows}); @override Widget build(BuildContext context){if(rows.isEmpty)return const _EmptyLine(text:'Weekly attendance data unavailable');final maxV=rows.map((e)=>(e['present']??0) as int).fold<int>(1,(a,b)=>a>b?a:b);return Row(crossAxisAlignment:CrossAxisAlignment.end,children:[for(final r in rows)Expanded(child:Padding(padding:const EdgeInsets.symmetric(horizontal:5),child:Column(mainAxisAlignment:MainAxisAlignment.end,children:[Text('${r['present']??0}',style:const TextStyle(fontSize:10,color:_muted)),const SizedBox(height:6),Expanded(child:Align(alignment:Alignment.bottomCenter,child:Container(width:22,height:((r['present']??0) as int)/maxV*115,decoration:BoxDecoration(color:_blue,borderRadius:BorderRadius.circular(6))))),const SizedBox(height:8),Text(r['label']?.toString()??'',style:const TextStyle(fontSize:10,color:_muted))])))]);}}
class _TaskDonut extends StatelessWidget { final Map<String,dynamic> tasks; const _TaskDonut({required this.tasks}); @override Widget build(BuildContext context){final values=[(tasks['completed']??0) as int,(tasks['in_progress']??0) as int,((tasks['todo'] ?? 0) as int) + ((tasks['in_review'] ?? 0) as int)];final total=values.fold<int>(0,(a,b)=>a+b);final colors=[_green,_blue,const Color(0xFFE5A43B)];return Row(children:[SizedBox(width:130,height:130,child:CustomPaint(painter:_DonutPainter(values,colors),child:Center(child:Column(mainAxisSize:MainAxisSize.min,children:[Text('$total',style:const TextStyle(fontSize:23,fontWeight:FontWeight.w800,color:_ink)),const Text('Tasks',style:TextStyle(fontSize:10,color:_muted))])))),const SizedBox(width:20),Expanded(child:Column(mainAxisAlignment:MainAxisAlignment.center,children:[for(var i=0;i<3;i++)Padding(padding:const EdgeInsets.symmetric(vertical:6),child:Row(children:[Container(width:9,height:9,decoration:BoxDecoration(color:colors[i],borderRadius:BorderRadius.circular(3))),const SizedBox(width:8),Expanded(child:Text(['Completed','In Progress','Pending'][i],style:const TextStyle(fontSize:12,color:_muted))),Text('${values[i]}',style:const TextStyle(fontWeight:FontWeight.w700,color:_ink))]))]))]);}}
class _DonutPainter extends CustomPainter { final List<int> values; final List<Color> colors; _DonutPainter(this.values,this.colors); @override void paint(Canvas canvas,Size size){final total=values.fold<int>(0,(a,b)=>a+b);if(total==0)return;var start=-1.5708;final rect=Offset.zero&size;for(var i=0;i<values.length;i++){final sweep=values[i]/total*6.28318;final p=Paint()..color=colors[i]..style=PaintingStyle.stroke..strokeWidth=15..strokeCap=StrokeCap.round;canvas.drawArc(rect.deflate(9),start,sweep-0.035,false,p);start+=sweep;}}@override bool shouldRepaint(covariant _DonutPainter old)=>old.values!=values;}
String _duration(int s){final h=s~/3600;final m=(s%3600)~/60;return h>0?'${h}h ${m}m':'${m}m';}
const _months=['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
