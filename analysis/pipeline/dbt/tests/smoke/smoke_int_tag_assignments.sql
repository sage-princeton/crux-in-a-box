-- Native tags attach to the trace while phase metadata stays on its observation.
select 'tag assignment scope' as violation
where (select count(*) from {{ ref('int_tag_assignments') }}) <> 2
   or not exists (
       select 1 from {{ ref('int_tag_assignments') }}
       where entity_type = 'observation' and entity_id = 'generation' and origin = 'metadata'
   )
   or not exists (
       select 1 from {{ ref('int_tag_assignments') }}
       where entity_type = 'trace' and entity_id = 'trace' and origin = 'tags'
   )
