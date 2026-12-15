// C 组。将方阵和遥感结果按业务 ID 关联，不按数组位置关联。
export function layers(context) {
  const stats = new Map(context.remote.geoJson.features.map(f=>[f.properties.arrayId,f]));
  return context.site.arrays.map(a=>({array:a,feature:stats.get(a.id)??null}));
}
