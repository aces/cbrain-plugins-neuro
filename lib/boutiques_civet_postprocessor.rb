
#
# CBRAIN Project
#
# Copyright (C) 2026
# The Royal Institution for the Advancement of Learning
# McGill University
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#

# This module provides wrapping code for adjusting and verifying
# the CIVET outputs produced by CIVET-NHP.
# It is hardcoded to look into the folder 'civet_out' for the
# outputs.
module BoutiquesCivetPostprocessor

  # Note: to access the revision info of the module,
  # you need to access the constant directly, the
  # object method revision_info() won't work.
  Revision_info=CbrainFileRevision[__FILE__] #:nodoc:

  ############################################
  # Bourreau (Cluster) Side Modifications
  ############################################

  # Overrides CBRAIN's own method to add some validation
  # checks, all of them performed before the standard code.
  def save_results

    # Extract the name of the main folder where CIVET outputs are produced,
    # as specified by the boutiques descriptor; typically 'civet_out'.
    descriptor = self.descriptor_for_save_results
    config     = descriptor.custom_module_info('BoutiquesCivetPostprocessor')
    return super if config.blank? # nothing configured? skip
    base = config['folder_name']
    return super if base.blank? # nothing configured? skip

    # Quick sanity checks

    cb_error "Current directory is not the task's work directory?" unless self.we_are_in_workdir

    if ! File.directory?(base)
      self.addlog "Error: no #{base} folder found?"
      return false # Failed On Cluster
    end

    # Under civet_out there are supposed to be at least one sub folder;
    # each is a distinct CIVET output for a subject.
    civouts = Dir.glob("#{base}/*").reject { |entry| ! File.directory?(entry) } # also exclude References.txt
    if civouts.empty?
      self.addlog "Error: no CIVET outputs found under the folder #{base}"
      return false # Failed On Cluster
    end

    pretty_subs = civouts.map { |e| e.sub "#{base}/","" }.join(", ")
    self.addlog "Found #{civouts.size} outputs for these subjects: #{pretty_subs}"

    # Clean up References.txt by copying it into each CIVET output
    if File.file?("#{base}/References.txt")
      civouts.each do |entry|
        system "cp", "#{base}/References.txt", entry
      end
      File.unlink "#{base}/References.txt"
    end

    # Check each CIVET outputs for failures
    num_bad_subs = 0
    civouts.each do |entry|
      failed_files = Dir.glob("#{entry}/logs/*.failed")
      next if failed_files.empty?
      sub=entry.sub "#{base}/",""
      self.addlog "Error: for subject '#{sub}' we found these failed staged: #{failed_files.join(", ")}"
      num_bad_subs += 1
    end

    # If we found any failed output, the task has failed
    if num_bad_subs > 0
      self.addlog "A total of #{num_bad_subs} subjects have failed out of #{civouts.size} subjects" if civouts.size > 1
      return false
    end

    # Otherwise, proceed with the standard post-processing code, which will save the results
    super
  end

end

